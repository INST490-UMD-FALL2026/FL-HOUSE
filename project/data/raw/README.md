# Raw files

These are the public files we downloaded and built FL-HOUSE from. **Downloaded** is when we saved our copy. **Publisher's date** is the date the publisher's server gave for the file at that time, when it gave one. Times are U.S. Eastern unless marked UTC.

Files marked **Drive** are not in this repository. Most contain people's names: property owners, company officers and agents, and buyers and sellers in sales records. The rest are too large for GitHub or list parcels whose owners asked the county to keep their records confidential. They are in a separate Google Drive folder, `FL-HOUSE raw files`, shared with our instructor. That folder has the same layout as this repository, so its `project` folder can be copied over this one.

To check that your copies match ours byte for byte, run this from the top folder of the repository:

```
sha256sum -c project/data/raw/SHA256SUMS.txt
```

The publishers replace these files over time. A fresh download will usually be a newer version. The database steps use the newest download in each folder, so a new download gives different numbers. The privacy step and the map fix refuse any file that isn't exactly ours.

## Files

| File in `project/data/raw/` | Source | Downloaded | Publisher's date | Where |
|---|---|---|---|---|
| `census-2026-09-28/summary_file/tracts_12031_12073/` (10 tables: B01003, B14007, B25003, B25007, B25064, B25070, B25071, B25072, B25119, B26001) | U.S. Census Bureau, American Community Survey 2020–2024 5-year [summary file](https://www2.census.gov/programs-surveys/acs/summary_file/2024/table-based-SF/data/5YRData/). We kept only the rows for Duval and Leon tracts; `project/scripts/fetch/census_acs_tiger.py` repeats that step (checked: same 10 files). | 2026-09-28, 9:35 PM | 2026-01-29 | Repo |
| `census-2026-09-28/vrt/B25070_12.csv.zip` | U.S. Census Bureau, [variance replicate table B25070](https://www2.census.gov/programs-surveys/acs/replicate_estimates/2024/data/5-year/140/B25070_12.csv.zip), used for margins of error | 2026-09-28, 9:39 PM | 2026-01-29 | Repo |
| `census-2026-09-28/docs/2020-2024_Variance_Replicate_Table_Documentation.pdf` | U.S. Census Bureau, [documentation for the table above](https://www2.census.gov/programs-surveys/acs/replicate_estimates/2024/documentation/5-year/2020-2024_Variance_Replicate_Table_Documentation.pdf) | 2026-09-29, 8:32 PM | 2026-01-29 | Repo |
| `census-2026-09-28/tiger/` and `tiger-tracts/2026-11-10/tl_2024_12_tract.zip` | U.S. Census Bureau, [TIGER 2024 Florida tract map](https://www2.census.gov/geo/tiger/TIGER2024/TRACT/tl_2024_12_tract.zip). The two zip files are the same file, downloaded twice. | 2026-09-28, 9:35 PM; 2026-11-10, 03:34 UTC | 2025-06-27 | Repo |
| `dor-nal-duval/2026-11-10/duval_nal_2026.zip` | Florida Department of Revenue, [2026 final property roll for Duval](https://floridarevenue.com/property/dataportal/Documents/PTO%20Data%20Portal/Tax%20Roll%20Data%20Files/NAL/2026F/Duval%2026%20Final%20NAL%202026.zip) | 2026-11-10, 03:13 UTC | 2026-09-29 | Drive (its `manifest.json` is in the repo) |
| `dor-nal-leon/2026-11-10/leon_nal_2026.zip` | Florida Department of Revenue, [2026 final property roll for Leon](https://floridarevenue.com/property/dataportal/Documents/PTO%20Data%20Portal/Tax%20Roll%20Data%20Files/NAL/2026F/Leon%2047%20Final%20NAL%202026.zip) | 2026-11-10, 03:13 UTC | 2026-10-14 | Drive (its `manifest.json` is in the repo) |
| `dor-preliminary-2026-09-28/duval_26_2026P_SDF.zip` | Florida Department of Revenue, [2026 preliminary sales file for Duval](https://floridarevenue.com/property/dataportal/Documents/PTO%20Data%20Portal/Tax%20Roll%20Data%20Files/SDF/2026P/Duval%2026%20Preliminary%20SDF%202026.zip) | 2026-09-28, 9:34 PM | 2026-07-27 | Repo |
| `dor-final-sdf-2026-09-30/Duval_26_Final_SDF_2026.zip` | Florida Department of Revenue, [2026 final sales file for Duval](https://floridarevenue.com/property/dataportal/Documents/PTO%20Data%20Portal/Tax%20Roll%20Data%20Files/SDF/2026F/Duval%2026%20Final%20SDF%202026.zip) | 2026-09-30, 12:28 AM | 2026-09-29 | Repo |
| `sunbiz-2026-09-28/quarterly/cordata.zip` | Florida Department of State, Division of Corporations, quarterly corporation file, from its public SFTP server (`sftp.floridados.gov`, `Public/doc/Quarterly/Cor/cordata.zip`; [connection details](https://dos.fl.gov/sunbiz/other-services/data-downloads/), [file layout](https://dos.sunbiz.org/data-definitions/cor.html)) | 2026-09-28, 9:35 PM | July 10, 2026 (server listing) | Drive |
| `leon-county-2026-09-28/Certified_Data.csv` | Leon County Property Appraiser, [certified roll](https://search.leonpa.gov/Downloads/Certified_Data.csv) | 2026-09-28, 9:33 PM | 2026-09-28 | Drive |
| `leon-county-2026-09-28/Cert_Layout.xls` | Leon County Property Appraiser, [layout of the file above](https://www.leonpa.gov/Portals/0/Documents/Cert_Layout.xls) | 2026-09-28, 9:33 PM | 2023-10-24 | Drive |
| `leon-county-2026-09-28/SalesHistory.csv` | Leon County Property Appraiser, [sales history](https://search.leonpa.gov/Downloads/SalesHistory.csv) | 2026-09-28, 9:33 PM | 2026-09-28 | Drive |
| `leon-county-2026-09-28/SalesHistory_Layout.xls` | Leon County Property Appraiser, [layout of the file above](https://www.leonpa.gov/Portals/0/Documents/SalesHistory_Layout.xls) | 2026-09-28, 9:33 PM | 2023-10-24 | Drive |
| `leon-county-2026-09-28/ParcelShapeFiles.zip` | Leon County Property Appraiser, [parcel map](https://search.leonpa.gov/Downloads/ParcelShapeFiles.zip) | 2026-09-28, 9:33 PM | 2026-09-29 | Drive |
| `leon-county-2026-09-28/tlcgis_parnal_attributes.csv` | Tallahassee-Leon County GIS, [parcel map service](https://intervector.leoncountyfl.gov/intervector/rest/services/MapServices/TLC_OverlayParnal_D_WM/MapServer/0), all records without shapes | 2026-09-28, 9:40–9:43 PM | none given | Drive |
| `county-checks-2026-09-30/leon/protected-ids.json` | Tallahassee-Leon County GIS, same map service: the ID numbers of parcels marked confidential (`SECURE = 'S'`) | 2026-09-30, 4:44 AM | none given | Drive |
| `leon-protected-2026-11-12/leon-current-secure-taxids.json` | The same query, run again | 2026-11-12, 04:40 UTC | none given | Drive |
| `duval-county-2026-09/duval-real-estate-uncertified-2026-09-01.zip` | Duval County Property Appraiser, [real estate file, uncertified, as of 2026-09-01](https://www.jacksonville.gov/getContentAsset/c368bb72-1e98-4f70-a327-d670d39c1d22/135b97c9-84fa-4e82-b956-0fbccec4aa1f/DCPAO-REAL-ESTATE-PIPE-DELIMITED-TEXT-UNCERTIFIED-AS-OF-09-01-2026.zip?language=en) (renamed) | Saved 2026-09-21 (time not logged) | 2026-09-09 | Drive |
| `duval-county-2026-09/duval-sales-2026-09-01.zip` | Duval County Property Appraiser, [sales file as of 2026-09-01](https://www.jacksonville.gov/getContentAsset/5a103d08-0e9d-4308-83aa-eac617dd52f7/135b97c9-84fa-4e82-b956-0fbccec4aa1f/DCPAO-REAL-ESTATE-SALES-FIXED-FORMAT-TEXT-FILE-09-01-2026.zip?language=en) (renamed) | Saved 2026-09-21 (time not logged) | 2026-09-09 | Drive |
| `duval-county-2026-09/duval-gis-2026-09.zip` | Duval County Property Appraiser, [parcel map, September 2026](https://www.jacksonville.gov/getContentAsset/949c4591-38d4-425f-a5c4-b29aea7bebe3/135b97c9-84fa-4e82-b956-0fbccec4aa1f/GIS-Sep-2026.zip?language=en) (renamed) | Saved 2026-09-21 (time not logged) | 2026-09-09 | Drive |

The Duval county files are listed on the Property Appraiser's [data offerings page](https://www.jacksonville.gov/departments/property-appraiser/data-offerings).

## Files we made from the raw files

These are not downloads, but later steps read them.

| File | What it is | Where |
|---|---|---|
| `project/analysis/investigation-atlas/snapshot.jsonl.gz` | A saved copy of the database rows the website uses, taken on 2026-11-11. It was made before the privacy step, so it can hold company names the website hides. | Drive |
| `private-inputs/investigation.before.json` | The website's main data file before the privacy step. It can also hold company names the website hides. It goes next to the `project` folder, not inside it. | Drive |
| `project/dist/flhouse-workspace.json` | The tract and county summary the website started from, made once from the database | Repo |
