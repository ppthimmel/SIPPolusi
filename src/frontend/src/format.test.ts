import { describe, expect, it } from "vitest";
import { confidenceCategory, estimationSourceLabel, fmtDateTimeWib, fmtDistance, fmtGraphVersionDate, fmtMinutes, fmtNumber, fmtPercent, fmtWib, isOlderThanStaleLimit } from "./format";

describe("confidenceCategory (UT-FE-09a)", () => {
  it.each([
    [0.39, "rendah"],
    [0.4, "sedang"],
    [0.69, "sedang"],
    [0.7, "tinggi"],
    [0, "rendah"],
    [1, "tinggi"],
  ])("%s → %s", (score, expected) => {
    expect(confidenceCategory(score)).toBe(expected);
  });

  it("has no category without a score", () => {
    expect(confidenceCategory(null)).toBeNull();
    expect(confidenceCategory(undefined)).toBeNull();
    expect(confidenceCategory(Number.NaN)).toBeNull();
  });
});

describe("number formatting", () => {
  it("uses a decimal comma", () => {
    expect(fmtNumber(34.8, 1)).toBe("34,8");
    expect(fmtNumber(0.5, 2)).toBe("0,50");
  });
  it("writes units out", () => {
    expect(fmtMinutes(28.4)).toBe("28 menit");
    expect(fmtDistance(2215)).toBe("2,2 km");
    expect(fmtDistance(850)).toBe("850 m");
  });
  it("shows percent without sign (the caller adds it)", () => {
    expect(fmtPercent(-31.9)).toBe("31,9%");
    expect(fmtPercent(25)).toBe("25,0%");
  });
});

describe("fmtWib", () => {
  it("converts UTC to Western Indonesia Time", () => {
    expect(fmtWib("2026-09-21T05:00:00Z")).toBe("12.00 WIB");
    expect(fmtWib("2026-09-21T17:30:00Z")).toBe("00.30 WIB");
  });
  it("returns null for missing or invalid input", () => {
    expect(fmtWib(null)).toBeNull();
    expect(fmtWib("bukan tanggal")).toBeNull();
  });
});

describe("fmtDateTimeWib", () => {
  it("gives day, month, year and Jakarta time with its UTC offset", () => {
    expect(fmtDateTimeWib("2026-11-23T15:00:00Z")).toBe("23 November 2026, 22.00 WIB (GMT+7)");
    // Crosses midnight in Jakarta: the date is Jakarta's, not UTC's.
    expect(fmtDateTimeWib("2026-11-23T18:30:00Z")).toBe("24 November 2026, 01.30 WIB (GMT+7)");
    expect(fmtDateTimeWib(null)).toBeNull();
  });
});

describe("fmtGraphVersionDate", () => {
  it("reads the date in a road-graph version", () => {
    expect(fmtGraphVersionDate("jakarta-20261005")).toBe("5 Oktober 2026");
    expect(fmtGraphVersionDate("jakarta")).toBeNull();
    expect(fmtGraphVersionDate("jakarta-20261341")).toBeNull();
    expect(fmtGraphVersionDate(null)).toBeNull();
  });
});

describe("isOlderThanStaleLimit", () => {
  const now = Date.parse("2026-09-21T12:00:00Z");
  it("is stale beyond 3 hours", () => {
    expect(isOlderThanStaleLimit("2026-09-21T08:59:00Z", now)).toBe(true);
    expect(isOlderThanStaleLimit("2026-09-21T09:30:00Z", now)).toBe(false);
    expect(isOlderThanStaleLimit(null, now)).toBe(false);
  });
});

describe("estimationSourceLabel (TI-SE-10, D-07)", () => {
  it("does not claim satellite input for an IDW estimate", () => {
    const text = estimationSourceLabel("idw", ["pm25", "no2"]);
    expect(text).toContain("sensor darat");
    expect(text).toContain("tidak tersedia");
    expect(text).not.toContain("satelit");
  });
  it("names the pollutants that fell back when the model took part", () => {
    expect(estimationSourceLabel("hybrid", ["no2"])).toMatch(/satelit.*NO2 memakai interpolasi dari sensor darat/);
    expect(estimationSourceLabel("stgnn", [])).not.toContain("interpolasi");
  });
  it("describes each pollutant for the default pair (PM2.5 configured IDW, NO2 model)", () => {
    const text = estimationSourceLabel("hybrid", [], { pm25: "idw_p1_all", no2: "idw_xgboost_residual" });
    expect(text).toBe(
      "PM2.5: interpolasi dari sensor darat SPKU (IDW); NO2: model downscaling spasial dari data satelit, meteorologi, dan sensor darat",
    );
    expect(text).not.toMatch(/PM2\.5:[^;]*satelit/);
    expect(text).not.toContain("tidak tersedia"); // configured method, not a fallback
  });
  it("marks a per-pollutant fallback as unavailable model", () => {
    expect(estimationSourceLabel("idw", ["no2"], { pm25: "idw_p1_all", no2: "idw" })).toContain(
      "NO2: interpolasi dari sensor darat SPKU (IDW), karena modelnya tidak tersedia",
    );
  });
  it("stays neutral when the server does not say", () => {
    expect(estimationSourceLabel(null, [])).toBe("Estimasi spasial; sumbernya tidak dilaporkan server");
    expect(estimationSourceLabel("mixed", [])).toContain("Sebagian ruas");
  });
  it("labels a pollutant whose route edges mixed model and IDW explicitly", () => {
    const text = estimationSourceLabel("hybrid", [], { pm25: "mixed_idw", no2: "mixed" });
    expect(text).toBe(
      "PM2.5: interpolasi dari sensor darat SPKU (IDW); " +
        "NO2: sebagian ruas dari model downscaling spasial, sebagian dari interpolasi sensor darat SPKU (IDW)",
    );
  });
});
