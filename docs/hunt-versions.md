# Hunt: Showdown version timeline

Used to print the game version (e.g. `UPDATE 1.14`) on every scene card.
Machine-readable copy: [`data/hunt_versions.json`](../data/hunt_versions.json) (the
pipeline reads that file; keep both in sync).

## Method

* Dates scraped on 2026-12-05 from the *"Update X.Y"* pages of the community wiki
  (<https://huntshowdown.wiki.gg/wiki/Update>), each page states
  *"Update X.Y was released on the D of Month YYYY"*. These are **PC** release dates.
* A clip's version = the **latest listed update whose release date is on or before the
  clip's filename date**. NVIDIA names clips with local time; release is a (usually Tuesday)
  morning in Europe, so a clip recorded on release day before the patch went live may be
  labelled one version too new. Accepted error.
* Only major/minor updates are listed. Hotfix builds (`x.y.z.n`) are *not* tracked,
  so e.g. a clip from a hotfix week shows the parent update (`1.9`, not `1.9.0.2`).
* Library range: **2020-12-03 .. 2024-08-11**, i.e. Update 1.4.7 .. 1.16.2. Update 2.0
  (*Hunt: Showdown 1896*, 2024-08-15) is newer than every clip.
* If clips newer than 2024-08-15 appear, extend the table (wiki list continues at 2.0.1,
  2.1 ... up to 2.9.1 as of this research; Update 2.5 "Web of the Empress" 2025-09-24,
  2.6 2025-12-11 were seen in search results). Re-run the scrape recipe below.

## Table

| Version | Release date (PC) | Source | Clips in library |
|---|---|---|---|
| 1.4.5 | 2020-10-28 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.4.5) | 0 |
| 1.4.6 | 2020-11-04 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.4.6) | 0 |
| 1.4.7 | 2020-11-11 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.4.7) | 2 |
| 1.4.8 | 2020-12-14 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.4.8) | 245 |
| 1.4.9 | 2021-02-11 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.4.9) | 228 |
| 1.5 | 2021-03-09 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.5) | 297 |
| 1.5.1 | 2021-04-27 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.5.1) | 127 |
| 1.5.2 | 2021-05-19 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.5.2) | 208 |
| 1.5.3 | 2021-06-16 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.5.3) | 272 |
| 1.6 | 2021-07-20 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.6) | 231 |
| 1.6.1 | 2021-08-19 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.6.1) | 219 |
| 1.6.2 | 2021-10-12 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.6.2) | 160 |
| 1.7 | 2021-11-18 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.7) | 136 |
| 1.7.1 | 2021-12-07 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.7.1) | 317 |
| 1.7.2 | 2022-01-27 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.7.2) | 341 |
| 1.8 | 2022-03-16 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.8) | 304 |
| 1.8.1 | 2022-05-16 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.8.1) | 71 |
| 1.9 | 2022-07-13 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.9) | 184 |
| 1.10 | 2022-10-12 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.10) | 174 |
| 1.11 | 2022-12-07 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.11) | 462 |
| 1.12 | 2023-03-29 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.12) | 47 |
| 1.12.1 | 2023-04-20 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.12.1) | 33 |
| 1.13 | 2023-06-28 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.13) | 0 |
| 1.13.1 | 2023-08-23 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.13.1) | 36 |
| 1.14 | 2023-10-04 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.14) | 166 |
| 1.14.1 | 2023-11-29 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.14.1) | 51 |
| 1.15 | 2023-12-13 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.15) | 171 |
| 1.15.1 | 2024-02-14 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.15.1) | 34 |
| 1.16 | 2024-03-06 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.16) | 216 |
| 1.16.1 | 2024-05-08 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.16.1) | 95 |
| 1.16.2 | 2024-06-24 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/1.16.2) | 62 |
| 2.0 | 2024-08-15 | [wiki](https://huntshowdown.wiki.gg/wiki/Update/2.0) | 0 |

## Re-scrape recipe

The wiki blocks short User-Agents with an empty page; use a full browser UA:

```sh
curl -s -A "Mozilla/5.0 (X11; Linux x86_64) Firefox/130.0" \
  "https://huntshowdown.wiki.gg/wiki/Update/1.14" | grep -o -i -E "released on[^<.]{0,40}"
```

Known gap: the wiki's overview list omits some patches (1.4.5-1.4.7, 1.5.1, 1.5.3,
1.7.1 ...); those were fetched individually and are included above.
