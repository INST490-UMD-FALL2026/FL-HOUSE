# FL-HOUSE

Public records on renting and property ownership in Duval and Leon counties, Florida, brought together for the Southern Poverty Law Center.

**Website:** https://inst490-umd-fall2026.github.io/FL-HOUSE/

## What the website does

Start with a neighborhood (a Census tract) and see what renters there pay compared with what they earn, which organizations are recorded as owners of housing there, and the state company filing that matches each name. You can compare tracts, rank them, look up a single parcel, and download any table as a CSV file.

It joins five free public sources:

| Source | Published by |
|---|---|
| [Statewide property roll](https://floridarevenue.com/property/dataportal/Pages/default.aspx) | Florida Department of Revenue |
| County property records ([Duval](https://www.jacksonville.gov/departments/property-appraiser/data-offerings), [Leon](https://www.leonpa.gov/Downloads)) | Duval and Leon County Property Appraisers, Tallahassee-Leon GIS |
| [Sunbiz company registry](https://dos.fl.gov/sunbiz/other-services/data-downloads/) | Florida Department of State, Division of Corporations |
| [American Community Survey, 2020–2024](https://www2.census.gov/programs-surveys/acs/summary_file/2024/table-based-SF/) | U.S. Census Bureau |
| [Census tract maps, TIGER 2024](https://www2.census.gov/geo/tiger/TIGER2024/TRACT/) | U.S. Census Bureau |

## Reading the data

- The website shows organization names only. People's names and all addresses are left out.
- A matching name is a lead, not proof of who controls a company. One investor can use several companies, and two companies with similar names can be unrelated.
- Census numbers are estimates with a margin of error, which is wide for small areas. The site shows the range next to each estimate.

## How it works

The website is plain files, so GitHub Pages can host it for free with no server or database. When a reader searches, filters or opens a record, their browser runs the site's Python data code with [Pyodide](https://pyodide.org) (Python for the browser). The first search takes a few seconds while it starts. After that, answers are quick.

## What is in this repository

| Folder | What it holds |
|---|---|
| `docs/` | The published website. GitHub Pages serves this folder. |
| `docs/workspace/runtime/files/api/` | The Python code that answers the website's questions |
| `docs/workspace/runtime/files/api/data/` and `docs/workspace/runtime/files/app/data/` | The finished data. Large files are gzip-compressed. |
| `docs/workspace/runtime/pyodide/` | Pyodide 314.0.8 (Python 3.14), kept here so the site doesn't depend on another server |
| `site/` | The website's source code (React and TypeScript) |
| `project/` | The data pipeline: download tools, database build, and the steps that made the website's data |
| `project/data/raw/` | The raw files we downloaded, with their sources and download dates. Files with people's names, and files too large for GitHub, are on Drive. |
| `RUNBOOK.md` | How to set up and rebuild the data, step by step |

## Rebuilding the data

[RUNBOOK.md](RUNBOOK.md) explains how the data was made and how to rebuild it, with the commands and what you should see at each step. The raw files are listed in [project/data/raw/README.md](project/data/raw/README.md), with links and download dates. Files that contain people's names, and files too large for GitHub, are in a separate Google Drive folder, `FL-HOUSE raw files`, shared with our instructor.

## Turn on the website (once)

1. On GitHub, open the repository's **Settings → Pages**.
2. Under **Build and deployment**, set **Source** to **Deploy from a branch**, choose branch **main** and folder **/docs**, and save.
3. After a minute or two the site is live at https://inst490-umd-fall2026.github.io/FL-HOUSE/.

## Open it on your own computer

```
python3 -m http.server 8000 --directory docs
```

Then open http://localhost:8000/workspace/.

## Change the website

You need Node.js (we used version 24).

```
cd site
npm install
npm run build
```

Delete `docs/workspace/static/`, then copy everything in `site/dist/` into `docs/workspace/`. Leave `docs/workspace/runtime/` as it is.

## Use of AI

We used AI extensively throughout our work on FL-HOUSE, primarily for learning React state management, assessing visual libraries, debugging, iterative design, and UX/UI testing. The local models we used were Qwen4 from Alibaba and Nemotron from NVIDIA, running locally on a DGX Spark.

One of the highest-value use cases was being able to iteratively mock up and evaluate designs before writing code, saving us a ton of time with our trial and error of ideas. A lot of our ideas make sense on a high level, but being able to see how they would actually be incorporated into the page design wise before thinking how to implement the code is very helpful.

Our heaviest AI use was testing the website across different screen sizes, pages, and application states. Using Playwright and Qwen, we could have it comprehensively detect overlapping labels, cut-off text, and/or functional edge cases, such as pagination not resetting when switching census tracts. AI allowed us to test the website far more extensively than we could reasonably do manually, while maintaining full control over the engineering and design decisions.

## Limitations

- **We can't see who is behind an LLC.** Florida's company registry lists officers and registered agents, not owners. The federal beneficial ownership reports (FinCEN) are not public.
- **Duval buyers can't be identified.** Duval's sales file lists only the seller on each transfer, so purchases by businesses can't be counted there.
- **Two counties and five sources.** We looked at other sources, including HUD and Shimberg assisted-housing lists, state vacation-rental licenses and a Jacksonville eviction and code-enforcement search tool, but did not add them. The website's sources section lists them.
- **Some website data can't be rebuilt from scratch.** The database and the Census margins of error can be rebuilt from the raw files, and the main data file from our saved copy of the database rows, made on November 11, 2026. We checked that each comes out the same. A few features, such as owner profiles, the company network and purchase histories, were made with one-time steps we didn't create and save as scripts. Their data files are included, and [RUNBOOK.md](RUNBOOK.md) lists them.
- **The data is from fall 2026.** It comes from files we downloaded between September 21 and November 12, 2026. The offices update their files, so newer downloads will give different numbers.
- **Some raw files are not in this repository.** Files that contain people's names, and files too large for GitHub, are on Drive.
