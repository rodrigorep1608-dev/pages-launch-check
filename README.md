# Pages Launch Check

Catch three common Cloudflare Pages launch problems before deployment: overlapping Functions rules, canonical links pointing away from production, and sitemap entries missing from the static build.

**Offline and dependency-free.** It reads the directory you intend to deploy, makes no network requests and never changes the build. Python 3.10+.

## Quickstart

From this repository:

```sh
python3 check.py examples/demo --origin https://example.com
```

For your own site, run your normal build first. Replace the build folder and origin below with your own values:

```sh
python3 check.py path/to/dist --origin https://www.example.com
```

Exit codes: **0** no checked issues found, **1** issues found, **2** invalid command-line arguments. Each finding includes the check name and source file. Example:

```text
routes | _routes.json | exclude[0] '/en/' overlaps exclude[1] '/en/*'.
canonical | index.html:3 | Canonical 'https://branch.example.pages.dev/' points outside the production origin (Cloudflare Pages default/preview hostname).
sitemap | sitemap.xml | URL 'https://example.com/missing/' has no matching build file.
```

## What it checks

| Check | Behavior |
| --- | --- |
| `_routes.json` | Looks for version 1, invalid entries, and duplicates or intersections **within** each list. Deliberate overlap **between** include and exclude is allowed: exclude takes precedence. |
| HTML canonical links | Checks the destination origin of each authored HTML `rel="canonical"`. A preview/default `.pages.dev` or local URL is flagged when it is not the selected origin. Relative canonicals are allowed. |
| `sitemap.xml` | Checks local targets and follows same-origin child sitemaps. Recognizes direct files, directory `index.html`, and extensionless paths backed by `.html` files. |

Absent `_routes.json`, canonical tags or root `sitemap.xml` are not findings. This is a conservative static preflight, not a Cloudflare validator, a deployment test, or a full SEO audit. Same-list intersections are flagged for review even if a particular Cloudflare tooling version accepts them. It does not evaluate redirects, dynamic Functions, SPA fallbacks, HTML `<base>`, HTTP headers or external sites. It expects one production origin, so it is not intended for intentionally cross-domain canonicals or sitemaps. Run your normal Pages build and deployment checks separately.

Routing reference: [Cloudflare Pages Functions](https://developers.cloudflare.com/pages/functions/routing/).

## Tests

```sh
python3 -m unittest discover -s tests -v
```

The CI workflow runs the tests and the synthetic demo on Python 3.10–3.13. No credentials or external services are needed by the checker.

## License

Publication does not itself grant an open-source license. A license has not yet been selected.
