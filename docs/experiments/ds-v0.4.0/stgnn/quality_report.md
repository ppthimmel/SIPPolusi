# Laporan kualitas FeatureMatrix ST-GNN

1.624.590 baris × 89 kolom: 990 sel (110 berlabel) × 1641 jam, 2026-09-12T02:00:00+00:00 s.d. 2026-11-19T11:00:00+00:00 (eksklusif).

| Pemeriksaan | Status | Rincian |
|---|---|---|
| manifest lengkap dan hash keluaran cocok | lolos | status complete; hash wajib 4: hilang [], tak dikenal [], tidak cocok [] |
| kolom dan tipe fitur sesuai data dictionary | lolos | 89 kolom |
| kolom dan tipe label sesuai data dictionary | lolos | 16 kolom |
| cakupan sel × jam lengkap | lolos | 990 sel × 1.641 jam = 1.624.590; tersedia 1.624.590 baris |
| tanpa kunci ganda | lolos | fitur (grid_id, time_utc): 0; label (station_uuid, time_utc): 0 |
| penanda ketersediaan konsisten dengan NaN | lolos | 0 pelanggaran pada 21 penanda |
| tanpa kebocoran waktu (sumber tersedia <= time_utc, tanpa label di fitur) | lolos | 0 pelanggaran |
| setiap label memiliki baris fitur | lolos | 0 label tanpa fitur |

## Ketersediaan per fitur

| Penanda | Tersedia | Minimum per jam |
|---|---|---|
| `no2_mol_m2_available` | 100,0% | 100,0% |
| `ntl_available` | 100,0% | 100,0% |
| `temperature_2m_available` | 100,0% | 100,0% |
| `relative_humidity_2m_available` | 100,0% | 100,0% |
| `wind_speed_10m_available` | 100,0% | 100,0% |
| `wind_direction_10m_available` | 100,0% | 100,0% |
| `boundary_layer_height_available` | 100,0% | 100,0% |
| `precipitation_available` | 100,0% | 100,0% |
| `surface_pressure_available` | 100,0% | 100,0% |
| `geoscf_pm25_ugm3_available` | 100,0% | 100,0% |
| `geoscf_no2_ugm3_available` | 100,0% | 100,0% |
| `geoscf_fcst_pm25_ugm3_available` | 100,0% | 100,0% |
| `geoscf_fcst_no2_ugm3_available` | 100,0% | 100,0% |
| `hour_sin_available` | 100,0% | 100,0% |
| `hour_cos_available` | 100,0% | 100,0% |
| `weekday_sin_available` | 100,0% | 100,0% |
| `weekday_cos_available` | 100,0% | 100,0% |
| `ndvi_available` | 96,5% | 95,9% |
| `ndbi_available` | 96,5% | 95,9% |
| `lst_c_available` | 3,5% | 3,5% |
| `dist_nearest_sensor_m_available` | 100,0% | 100,0% |

## Umur data (jam)

| Sumber | Min | Median | Maks |
|---|---|---|---|
| Landsat NDVI | 33,0 | 931,0 | 6007,0 |
| Sentinel-5P NO2 | 0,7 | 43,9 | 528,1 |
| VIIRS NTL | 178,0 | 678,0 | 1522,0 |
| GEOS-CF PM2.5 | 7,0 | 18,0 | 29,0 |
| GEOS-CF NO2 | 7,0 | 18,0 | 29,0 |
| Open-Meteo | 3,0 | 5,0 | 8,0 |
| GEOS-CF fcst PM2.5 (lead) | 10,0 | 22,0 | 35,0 |

## Label

138.488 baris stasiun-jam dari 111 stasiun; PM2.5 finite 138.157, NO2 finite 18.207.

| Split | Baris | Stasiun | Awal | Akhir |
|---|---|---|---|---|
| train | 69.938 | 79 | 2026-09-13 01:00:00+00:00 | 2026-10-28 00:00:00+00:00 |
| validation | 2.428 | 16 | 2026-10-29 01:00:00+00:00 | 2026-11-05 00:00:00+00:00 |
| test | 2.517 | 15 | 2026-11-06 01:00:00+00:00 | 2026-11-19 10:00:00+00:00 |
| none | 63.605 | 107 | 2026-09-13 02:00:00+00:00 | 2026-11-19 10:00:00+00:00 |
