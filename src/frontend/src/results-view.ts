import { compareToFastest, type Comparison } from "./compare";
import { clear, h, icon } from "./dom";
import {
  confidenceCategory,
  estimationSourceLabel,
  fmtDistance,
  fmtExposure,
  fmtMinutes,
  exposureUnitLabel,
  fmtNumber,
  fmtPercent,
  fmtDateTimeWib,
  fmtGraphVersionDate,
} from "./format";
import { tr } from "./i18n";
import { openIndexInfo } from "./index-info";
import { exposureDisclaimer, exposureDisclaimerShort } from "./notices";
import { optionTitle } from "./route-options";
import type { Mode, RouteOptionKey, RouteOptions } from "./types";

export interface ResultViewOptions {
  result: RouteOptions;
  mode: Mode;
  /** Starts navigation along one of the routes (TI-SE-13). */
  onNavigate: (key: RouteOptionKey) => void;
  /** Shown above the routes, e.g. why navigation could not start. */
  notice?: { title: string; text: string } | null;
  /** Streets already found for the routes' "via" lines. */
  names?: Partial<Record<RouteOptionKey, string>>;
  /** The route row shown as selected; the first one by default. */
  selected?: RouteOptionKey;
  /** The user chose another route row. */
  onSelect?: (key: RouteOptionKey) => void;
}

/** Rebuilds the result panel (Gambar 3.1b, 3.4), shown below the trip form. Returns its
 *  heading, whose text says how many routes were found. */
export function renderResult(container: HTMLElement, opts: ResultViewOptions): HTMLElement {
  const { result } = opts;
  const { metadata } = result;
  const count = result.options.length;

  clear(container);

  const heading = h(
    "h2",
    { class: "visually-hidden", tabindex: "-1", id: "result-title" },
    count > 1 ? tr(`${count} rute ditemukan`, `${count} routes found`) : tr("Rute ditemukan", "Route found"),
  );

  container.append(heading);

  if (opts.notice) container.append(notice("warn", opts.notice.title, opts.notice.text, "alert"));

  if (metadata.missingEdgeCount > 0) {
    container.append(
      notice(
        "info",
        tr("Sebagian ruas tanpa estimasi", "Some segments have no estimate"),
        tr(
          `${fmtNumber(metadata.missingEdgeCount, 0)} ruas pada area rute tidak punya estimasi polutan; nilainya diisi median wilayah dengan keyakinan 0. Angka paparan bisa kurang akurat.`,
          `${fmtNumber(metadata.missingEdgeCount, 0)} segments in the route area have no pollutant estimate; they are filled with the area median at confidence 0. Exposure figures may be less accurate.`,
        ),
      ),
    );
  }
  // The cleanest or balanced route could not be computed (request failed, or the Backend fell
  // back to the fastest route): say so, since the list is shorter than usual for that reason.
  if (result.unavailable.length > 0) {
    const names = result.unavailable.map((k) => optionTitle([k]).toLowerCase()).join(tr(" dan ", " and "));
    const plural = result.unavailable.length > 1;
    container.append(notice(
      "info",
      tr("Sebagian pilihan rute tidak tersedia", "Some route options are unavailable"),
      tr(
        `Rute ${names} tidak dapat dihitung saat ini; rute lain tetap ditampilkan.`,
        `The ${names} ${plural ? "routes" : "route"} cannot be calculated right now; the other routes are shown.`,
      ),
    ));
  }

  container.append(estimateNote());
  container.append(routeList(result, opts));

  const detail = detailSection(result);
  container.append(detail);
  return heading;
}

function notice(kind: "warn" | "info", title: string, text: string, role?: "alert"): HTMLElement {
  return h(
    "div",
    { class: `notice notice-${kind}`, role: role ?? (kind === "warn" ? "status" : undefined) },
    icon(kind === "warn" ? "warn" : "info", 18),
    h("div", {}, h("strong", {}, title), h("p", {}, text)),
  );
}

/** The option's name, with the green heart-and-leaf mark right after "Paling bersih" when the
 *  route is the cleanest one (it comes first in a merged name, "Paling bersih · Paling cepat"). */
function titleParts(keys: readonly RouteOptionKey[], title: string): (string | HTMLElement)[] {
  if (!keys.includes("cleanest")) return [title];
  const [first, ...rest] = title.split(" · ");
  const mark = icon("clean", 15);
  mark.classList.add("route-clean-icon");
  return [first, mark, ...(rest.length ? [` · ${rest.join(" · ")}`] : [])];
}

/** The route's exposure against the fastest route's: "▼ 0,3%" (lower), "▲ 2,1%" (higher) or "± 0%",
 *  with the same in words for screen readers and as a tooltip. Null when it cannot be told (no
 *  exposure on the fastest route) or for the fastest route itself. The time difference needs no
 *  words: both times are on screen. */
export function deltaText(c: Comparison): { text: string; label: string; tone: "lower" | "higher" | "same" } | null {
  if (c.kind === "identical" || c.kind === "none" || c.kind === "unknown") return null;
  if (c.kind === "same") {
    return { text: "± 0%", label: tr("Paparan setara rute paling cepat", "Same exposure as the fastest route"), tone: "same" };
  }
  const pct = fmtPercent(c.deltaExposurePct!);
  return c.kind === "lower"
    ? { text: `▼ ${pct}`, label: tr(`Paparan ${pct} lebih rendah dari rute paling cepat`, `${pct} less exposure than the fastest route`), tone: "lower" }
    : { text: `▲ ${pct}`, label: tr(`Paparan ${pct} lebih tinggi dari rute paling cepat`, `${pct} more exposure than the fastest route`), tone: "higher" };
}

/** Routes as a list, one row each, like a directions panel: mode icon, "via" line, time and
 *  distance on the right, then the exposure and how the route compares with the fastest one.
 *  Every row has its own navigation button; the selected row is marked, and choosing another row
 *  (or navigating it) moves the selection and the map emphasis. */
function routeList(result: RouteOptions, opts: ResultViewOptions): HTMLElement {
  const list = h("ul", { class: "route-list", "aria-label": tr("Pilihan rute", "Route options") });
  const rows = new Map<RouteOptionKey, { li: HTMLLIElement; pick: HTMLButtonElement }>();
  const select = (key: RouteOptionKey, notify: boolean) => {
    for (const [k, { li, pick }] of rows) {
      li.classList.toggle("is-selected", k === key);
      pick.setAttribute("aria-pressed", String(k === key));
    }
    if (notify) opts.onSelect?.(key);
  };

  const exposureLabel = result.exposureUnit === "index_min" ? tr("Paparan", "Exposure") : tr("Paparan PM2.5", "PM2.5 exposure");
  for (const { key, keys, route: r } of result.options) {
    const title = optionTitle(keys);
    const via = opts.names?.[key];
    const delta = keys.includes("fastest") ? null : deltaText(compareToFastest(r, result.fastest));
    const pick = h(
      "button",
      { type: "button", class: "route-pick", "aria-pressed": "false", onclick: () => select(key, true) },
      h("span", { class: "route-mode", "aria-hidden": "true" }, icon(opts.mode === "bike" ? "bike" : "walk", 22)),
      // The option's name first, the street it runs along under it (filled in once known).
      h(
        "span",
        { class: "route-main" },
        h("span", { class: "route-title" }, ...titleParts(keys, title)),
        h("span", { class: "route-via", id: `route-via-${key}` }, via ? tr(`via ${via}`, `via ${via}`) : ""),
      ),
      h("span", { class: "route-time" }, h("strong", { class: "mono" }, fmtMinutes(r.travelTimeMin)), h("span", { class: "mono" }, fmtDistance(r.distanceM))),
    );
    // Exposure and confidence on their own line under the select button (an info button cannot sit
    // inside another button); a click on the line still selects the row.
    const tip = exposureTip(result.exposureUnit);
    const details = h(
      "div",
      { class: "route-details", onclick: (e: Event) => !(e.target as HTMLElement).closest(".info-tip, .info-pop") && select(key, true) },
      h(
        "span",
        { class: "route-meta" },
        // One line: the exposure, then against the fastest route's (PF-09), then ⓘ. Where the panel
        // is too narrow it breaks once, before the comparison, which keeps the ⓘ with it.
        h(
          "span",
          { class: "route-exposure" },
          h("span", {}, `${exposureLabel} ${fmtExposure(r.exposure)} ${exposureUnitLabel(result.exposureUnit)}`, delta ? null : tip.button),
          delta && " ",
          delta && h(
            "span",
            {},
            h("span", { class: `route-delta is-${delta.tone}`, title: delta.label, "aria-hidden": "true" }, delta.text),
            h("span", { class: "visually-hidden" }, delta.label),
            tip.button,
          ),
        ),
        // How sure the model is of that number, on the line under it (transparency).
        confidenceText(r.confidence) && h("span", { class: "route-confidence" }, confidenceText(r.confidence)),
      ),
      tip.pop,
    );
    const extra = h(
      "div",
      { class: "route-extra" },
      h(
        "button",
        {
          type: "button",
          class: "primary nav-start",
          "aria-label": tr(`Mulai navigasi: ${title}`, `Start navigation: ${title}`),
          onclick: () => {
            select(key, true);
            opts.onNavigate(key);
          },
        },
        icon("navigate", 18),
        ` ${tr("Mulai navigasi", "Start navigation")}`,
      ),
    );
    const li = h("li", { class: "route-row" }, pick, details, extra);
    rows.set(key, { li, pick });
    list.append(li);
  }
  select(opts.selected && rows.has(opts.selected) ? opts.selected : result.options[0].key, false);
  return list;
}

/** "Keyakinan rendah": the category of the model's confidence in a route's exposure estimate
 *  (score 0–1: rendah < 0,4 ≤ sedang < 0,7 ≤ tinggi), without the number; null when the server sent none. */
export function confidenceText(score: number | null): string | null {
  const cat = confidenceCategory(score);
  if (!cat) return null;
  const word = { rendah: tr("rendah", "low"), sedang: tr("sedang", "medium"), tinggi: tr("tinggi", "high") }[cat];
  return tr(`Keyakinan ${word}`, `Confidence ${word}`);
}

let tipCount = 0;

/** PNF-07 under the exposure comparison: a short line always in view, the full disclaimer behind ⓘ. */
function estimateNote(): HTMLElement {
  const tip = toggletip(tr("Tentang estimasi paparan", "About the exposure estimate"), [h("p", {}, exposureDisclaimer())]);
  return h("div", { class: "estimate-note", id: "estimate-note" }, h("span", {}, exposureDisclaimerShort(), tip.button), tip.pop);
}

/** "ⓘ" after a route's exposure, explaining the index and how the route's figure is worked out.
 *  A toggletip: hovering or focusing shows the bubble, a click or tap keeps it open until a
 *  click elsewhere, another click, or Escape. The bubble's text is in the page (not a title
 *  attribute), so touch and screen-reader users get it too. */
function exposureTip(unit: RouteOptions["exposureUnit"]): { button: HTMLButtonElement; pop: HTMLElement } {
  const more = h("button", { type: "button", class: "link-btn info-pop-more", onclick: () => openIndexInfo() }, tr("Selengkapnya", "More"));
  const body =
    unit === "index_min"
      ? [
          h("p", {}, tr(
            "Indeks: rata-rata PM2.5 dan NO₂ setelah masing-masing dibagi ambang pedoman WHO-nya.",
            "The index averages PM2.5 and NO₂ after dividing each by its WHO guideline.",
          )),
          h("p", {}, tr("Paparan = indeks × menit, dijumlah sepanjang rute.", "Exposure = index × minutes, summed along the route.")),
        ]
      : [
          h("p", {}, tr("Paparan = konsentrasi PM2.5 × menit, dijumlah sepanjang rute.", "Exposure = PM2.5 concentration × minutes, summed along the route.")),
        ];
  return toggletip(tr("Apa arti angka paparan ini?", "What does this exposure figure mean?"), [...body, more]);
}

/** A toggletip: "ⓘ" whose bubble opens on hover or focus and stays open after a click or tap
 *  until a click elsewhere, another click, or Escape. */
function toggletip(label: string, content: HTMLElement[]): { button: HTMLButtonElement; pop: HTMLElement } {
  const id = `info-pop-${++tipCount}`;
  const pop = h("div", { class: "info-pop", id, role: "status", hidden: true }, ...content);
  const button = h(
    "button",
    { type: "button", class: "info-tip", "aria-label": label, "aria-expanded": "false", "aria-controls": id },
    icon("info", 15),
  );

  let pinned = false;
  const show = (on: boolean) => {
    pop.hidden = !on;
    button.setAttribute("aria-expanded", String(on));
  };
  const outside = (e: Event) => {
    if (!button.contains(e.target as Node) && !pop.contains(e.target as Node)) close();
  };
  const close = () => {
    pinned = false;
    show(false);
    document.removeEventListener("pointerdown", outside, true);
  };
  button.addEventListener("click", (e) => {
    e.stopPropagation();
    pinned = !pinned;
    show(pinned);
    if (pinned) document.addEventListener("pointerdown", outside, true);
    else document.removeEventListener("pointerdown", outside, true);
  });
  for (const el of [button, pop]) {
    el.addEventListener("mouseenter", () => show(true));
    el.addEventListener("mouseleave", (e) => {
      const to = (e as MouseEvent).relatedTarget as Node | null;
      if (!pinned && !(to && (button.contains(to) || pop.contains(to)))) show(false);
    });
  }
  button.addEventListener("focus", () => show(true));
  button.addEventListener("blur", (e) => {
    if (!pinned && !pop.contains((e as FocusEvent).relatedTarget as Node | null)) show(false);
  });
  for (const el of [button, pop]) {
    el.addEventListener("keydown", (e) => {
      if ((e as KeyboardEvent).key === "Escape" && !pop.hidden) {
        e.stopPropagation();
        close();
        button.focus();
      }
    });
  }
  return { button, pop };
}

/** Fills in the "via …" line of a route row once its street is known. */
export function setRouteVia(container: HTMLElement, key: RouteOptionKey, street: string): void {
  const el = container.querySelector<HTMLElement>(`#route-via-${key}`);
  if (el) el.textContent = tr(`via ${street}`, `via ${street}`);
}

function detailSection(resp: RouteOptions): HTMLElement {
  const m = resp.metadata;
  const rows: [string, string][] = [];
  const airQuality = fmtDateTimeWib(m.timeWindowStart);
  if (airQuality) rows.push([tr("Data kualitas udara", "Air-quality data"), airQuality]);
  rows.push([tr("Sumber estimasi", "Estimate source"), estimationSourceLabel(m.estimationSource, m.downscalingFallback, m.pollutantSources)]);
  if (m.graphVersion) {
    rows.push([tr("Versi data jalan", "Road data version"), fmtGraphVersionDate(m.graphVersion) ?? m.graphVersion]);
  }

  return h(
    "details",
    { class: "details" },
    h("summary", {}, tr("Sumber data dan versi", "Data sources and versions")),
    h("dl", { class: "detail-list" }, ...rows.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)])),
  );
}
