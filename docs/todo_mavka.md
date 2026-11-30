# MAVKA / lc_approx backlog

**Audience:** agents and developers. Do not start from chat history; this
file is the agreed backlog for the MAVKA phenomenological fits. Default
remains think first; implement only when the developer asks, one ticket
at a time.

These IDs are **M1 to M6**. They are not rows in [TODO.md](TODO.md). Do not
renumber them into that file.

Science citations stay as they are: Andrych, Andronov & Chinarova (2020),
*J. Phys. Stud.* 24, 1902; for WSAP/WSL also Andrych et al. (2018) and
Andronov (2012). The code copyright on the methods stays with Maksym
Yu. Pyatnytskyy (MIT). See `skvo_veb/utils/mavka/NOTICE`.

**Two trees:**

| Tree | Path | Role |
|------|------|------|
| Fork (library) | `/home/voz/projects/UPJS/lc_approx` | Becomes the installable package. Core methods stay in `ila_code/ila.py`. |
| Host app | this repo, `skvo_veb/utils/mavka/` | Page orchestration, Plotly, compact `.dat`, review UI. Calls the package. |

The fork remote the developer owns is
[olgavoz1971/lc_approx](https://github.com/olgavoz1971/lc_approx). Upstream
is [mpyat2/lc_approx](https://github.com/mpyat2/lc_approx).

**Hard constraints (every ticket):**

- Do not edit `f_AP`, `f_WSAP`, `f_WSL`, `f_A`, the `*_a` evaluators,
  `approx`, or `method_result`.
- Do not rename those functions, change `method_result`'s arguments, or
  change `approx`'s default `maxfev` (12000). The CLI passes 100000 from
  `ila_ap.py`; that constant stays in the script.
- Do not "fix" `utils.generate_curve`'s `f_WSAPA_a` branch. `ila.py` has
  no such function.
- Do not turn `split_lc.py` into an importable library. It runs
  `argparse` at import time.
- Do not commit, push, or change git remotes unless the developer asks
  in that ticket. Never push to `mpyat2/lc_approx`.
- PyPI upload is out of scope.
- In the host app, do not import `ila_code.utils` (matplotlib, colorama,
  argparse). Import `ila_code.ila` only.

---

## Open

| ID | Title | Status | Where |
|----|-------|--------|-------|
| M5 | Call `ila_code.ila` from the MAVKA page; drop the rewritten formulas | Open | `skvo_veb_2` |
| M6 | Citations, then agent skills on the stable import surface | Open | both |

Order: M1, M2, M3 on the fork. Then M4, M5, M6 on the app. M6's skill
half waits until M3 is in use.

## Done

| ID | Title | Status |
|----|-------|--------|
| M1 | Point the local clone at the fork | Done |
| M2 | Freeze golden CLI numbers | Done |
| M3 | Make the fork installable; core files unchanged | Done |
| M4 | Editable sibling dependency from this app | Done |

---

## Ticket M1 — Point the local clone at the fork

**Repo:** `/home/voz/projects/UPJS/lc_approx`.

### Goal

Packaging work happens on the developer's fork, in the sibling directory
that already sits beside `skvo_veb_2`.

### Current state

The directory exists and is a clean checkout of upstream:

- `origin` is `https://github.com/mpyat2/lc_approx.git`
- `HEAD` is `aed6486` (`Fixed method (from WSAP to WSL) in a demo script`)
- There is no `pyproject.toml`
- The GitHub fork
  [olgavoz1971/lc_approx](https://github.com/olgavoz1971/lc_approx) is one
  commit ahead of that tree: a README preamble. The local tree does not
  have that commit. The README on the fork mentions documentation and
  agent skills; those files are not in either tree.

### Do this

1. Add a remote (name `fork`, or replace `origin` only if the developer
   says so) for `https://github.com/olgavoz1971/lc_approx.git`.
2. Fast-forward the local branch onto the fork so the README preamble is
   present.
3. Leave `mpyat2/lc_approx` fetchable (as `upstream`) so later diffs
   against the original methods stay easy.

### Exit

`git status` clean. `git remote -v` shows the fork as the push target.
`git log -1` is the fork's README commit. No packaging files yet.

### Outcome (done)

The sibling directory already existed. It was not recreated.

- `origin` fetch and push: `https://github.com/olgavoz1971/lc_approx.git`
- `upstream` fetch: `https://github.com/mpyat2/lc_approx.git`. Push URL set to `DISABLE` so a push cannot go to upstream.
- `main` tracks `origin/main` and fast-forwarded `aed6486` to `7089ac2` (`Update README to reflect extended fork and documentation`). The only file that changed is `README.md`.
- Working tree clean. No `pyproject.toml`. Nothing pushed.

### Non-goals

Editing Python. Pushing. Changing the MIT licence text.

---

## Ticket M2 — Freeze golden CLI numbers

**Repo:** `/home/voz/projects/UPJS/lc_approx`. **Depends on M1.**

### Goal

A later packaging commit is acceptable when the same inputs produce the
same times of extremum. Record those numbers before M3 touches the tree.

### Current state

Linux demos call `python3 ila_ap.py` from the repo root and, by default,
open a matplotlib window (`testV405_Dra_AP.sh` and the other `*_AP.sh`,
`*_A.sh`, `*_WSAP.sh`, `*_WSL.sh`). Method `0` scripts (`*_0.sh`) plot
and exit. They do not write a result table. `approx_output/` holds only
a readme.

`ila_ap.py` writes a tab-separated result file (`--result`, default
`result.txt`) and an HTML preview (`--preview`). `--no-plot` skips the
interactive window. The result columns include Time of Extremum (TOM)
and TOM Uncertainty.

### Do this

1. Run `ila_ap.py` with `--no-plot`, an explicit `--result`, and an
   explicit `--preview`, for each method that the page exposes: AP, WSAP,
   WSL, A. Use the existing `test_data` files the shell demos already
   use (V405 Dra, KP Lyn). One run of `test_batch_approx.sh`'s inputs
   is enough for the batch path.
2. Store the result files in the repo (for example under
   `approx_output/golden/`). Keep the HTML previews out of the golden
   set; they embed base64 images and are not the numeric check.
3. Do not edit `ila.py`, the demo `.sh` files, or `MAXFEV` in
   `ila_ap.py` in order to obtain those files. Pass `--no-plot` only on
   the capture command.

### Exit

A short list in the fork README (or a `golden/README`) of the command
and the result path for each case. Re-running the command reproduces
the stored TOM column.

### Outcome (done)

Results are in `/home/voz/projects/UPJS/lc_approx/approx_output/golden/`.
Commands are listed in `approx_output/golden/README.md`. HTML previews
were written under `/tmp` and are not in the golden set. Nothing was
committed or pushed. `ila.py`, the demo scripts, and `MAXFEV` are unchanged.

Single-extremum files (one data row each):

| File | TOM |
|------|-----|
| `V405_Dra_AP.txt` | 2460217.3171977047 |
| `V405_Dra_WSAP.txt` | 2460217.3172473507 |
| `V405_Dra_WSL.txt` | 2460217.3172265897 |
| `V405_Dra_A.txt` | 2460217.3170852354 |
| `KP_Lyn-2_AP.txt` | 2459332.3615343003 |
| `KP_Lyn-2_WSAP.txt` | 2459332.3640136076 |
| `KP_Lyn-2_WSL.txt` | 2459332.3642107546 |
| `KP_Lyn-2_A.txt` | 2459332.360051891 |

The KP Lyn shell scripts invoke AP and A only. WSAP and WSL were run on
the same `test_data/KP_Lyn-2.dat` so each page method is stored.

Batch files follow `test_batch_approx.sh` (AP, WSAP, WSL on
`test_data/test_lc.tsv` with `test_data/lc_split.!`). Each file is a
header plus 61 rows. Method A is not in that script. Some rows are CLI
warnings with a `nan` TOM; they are stored as written.

A second run of every command matched the stored files byte for byte
(Python 3.10.12, NumPy 2.2.6, SciPy 1.14.0).

### Non-goals

New unit-test framework. Changing a number that does not match a
personal expectation. Method `0` (plot only).

---

## Ticket M3 — Make the fork installable; core files unchanged

**Repo:** `/home/voz/projects/UPJS/lc_approx`. **Depends on M2.**

### Goal

`pip install -e /home/voz/projects/UPJS/lc_approx` makes `import ila_code.ila`
work from another project. `python3 ila_ap.py ...` from the repo root
keeps working. Golden TOMs from M2 stay identical.

### Decisions (use these unless the developer overrides at the start of the ticket)

1. **Flat layout.** `ila_code/` stays at the repo root. A `src/` move
   would stop `python3 ila_ap.py` from finding `ila_code`, because the
   shell demos rely on the current directory.
2. **Names.** Distribution name `lc-approx`. Import package remains
   `ila_code`. A later alias module `lc_approx` that re-exports the
   public functions is optional and is not part of this ticket.
3. **Metadata only.** Add `pyproject.toml` (setuptools). Do not edit
   `ila_code/ila.py`, `ila_code/utils.py`, `ila_ap.py`, or `split_lc.py`.
4. **Library dependencies:** NumPy and SciPy, loose lower bounds, no
   upper caps. `ila.py` already imports only those.
5. **CLI extra** named `cli`: pandas, matplotlib, colorama. The web app
   does not install the extra.
6. **Version** `0.1.0` on the installable tree. Leave the CLI banner
   text (`Version 0.01`) as it is.
7. **Licence.** Keep the existing `LICENSE` and Pyatnytskyy's copyright.
   New files may add the developer's copyright on those files only.
8. **Package contents.** Ship `ila_code` only. Do not install
   `test_data/`, screenshots, or shell scripts as modules.

### Public surface this ticket freezes

From `ila_code.ila`:

- `approx(method, t_obs, m_obs, maxfev=12000)` returns
  `(params_opt, params_cov, param_warning)`.
- `method_result(method, params_opt, params_cov, t_min, t_max)` returns
  the seven-value tuple. `t_min` and `t_max` stay in the signature.
- `f_AP_a`, `f_WSAP_a`, `f_WSL_a`, `f_A_a` evaluate the model. They
  return lists.

`ila_code/__init__.py` stays empty, so `import ila_code.ila` does not
pull in `utils.py`.

### Exit

- Editable install succeeds.
- From a directory that is not the repo root, `import ila_code.ila`
  works and does not import matplotlib or colorama.
- `python3 ila_ap.py` with the M2 commands reproduces the golden TOM
  column.
- `ila.py` has no diff against M2.

### Outcome (done)

Added `pyproject.toml` and a `.gitignore` for build debris. No edits to
`ila_code/ila.py`, `ila_code/utils.py`, `ila_ap.py`, `split_lc.py`, or
`ila_code/__init__.py`. The CLI banner is still `Version 0.01`.
Committed on the fork as `dbf8a37` and not pushed (`main` is one
commit ahead of `origin/main`).

- Distribution `lc-approx` 0.1.0, import package `ila_code`.
- Runtime dependencies are unpinned `numpy` and `scipy`. Extra `cli` is
  `pandas`, `matplotlib`, `colorama`, and was not installed.
- A built wheel contains `ila_code/__init__.py`, `ila_code/ila.py`,
  `ila_code/utils.py`, and the MIT `LICENSE`. It does not contain
  `test_data/`, screenshots, or the shell scripts.
- System `pip` 22.0.2 cannot editable-install this tree (it asks Debian
  setuptools 59 for the PEP 660 hook). The app venv's pip was upgraded
  from 22.0.2 to 26.3, then
  `pip install -e /home/voz/projects/UPJS/lc_approx` succeeded there.
  Host application source was not edited. `requirements.txt` does not
  name the package yet (Ticket M4).
- From `/tmp`, the venv imports `ila_code.ila` from the sibling tree and
  does not load matplotlib, colorama, or pandas.
- Re-running the M2 commands with system `python3` reproduced the golden
  result files. `ila.py` has no diff.

### Non-goals

Rewriting the models into the style of `skvo_veb/utils/mavka/models.py`.
Adding `ApproxFitResult`. Swallowing `curve_fit` exceptions inside
`approx` (the CLI treats those as fatal). A six-point pre-check inside
`approx`. A C2-near-zero guard inside `method_result`. PyPI. Agent
skills (Ticket M6).

---

## Ticket M4 — Editable sibling dependency from this app

**Repo:** `skvo_veb_2`. **Depends on M3.**

### Goal

The app venv imports `ila_code.ila` from the sibling checkout, the same
way it imports `volightcurve` and `lc_discovery`.

### Current state

`requirements-local.txt.example` lists:

```text
-e ../volightcurve
-e ../lc_discovery
```

`requirements.txt` documents those two lines in a comment and does not
pin a machine path. `skvo_veb/utils/mavka/models.py` still contains the
rewritten formulas. Nothing in the app source imports `ila_code` yet.

The editable install itself was done during M3, into
`skvo_veb_2/.venv` (pip in that venv is 26.3). M4 is the requirements
lines, not a second install, unless that venv has been recreated.

### Do this

1. Add `-e ../lc_approx` to `requirements-local.txt.example`.
2. Add the same one-line comment next to the volightcurve / lc_discovery
   note in `requirements.txt`.
3. Install editable into the app venv when the developer asks:
   `pip install -e ../lc_approx`.
4. Do not put an absolute path into committed `requirements.txt`.
5. Do not pin `git+https://github.com/olgavoz1971/lc_approx.git@main`.
   A tag pin is a follow-up after M5 has been used for a while.

### Exit

In the app venv, `from ila_code.ila import approx, method_result` succeeds.
The MAVKA page still uses `models.py` (M5 is the switch).

### Outcome (done)

Added `-e ../lc_approx` to `requirements-local.txt.example` and the matching comment in `requirements.txt`. No absolute path and no git pin. The app venv already had the editable install from M3, so it was not installed again. `from ila_code.ila import approx, method_result` succeeds there. No module under `skvo_veb/` imports `ila_code`. `models.py` is still the page implementation.

### Non-goals

Deleting `models.py`. Changing the accordion.

---

## Ticket M5 — Call `ila_code.ila` from the MAVKA page; drop the rewritten formulas

**Repo:** `skvo_veb_2`. **Depends on M4.**

**Page:** Lightcurve Extrema Modeller (`/gp`), MAVKA accordion.
Code: `skvo_veb/pages/gp_for_oc.py`, `skvo_veb/utils/mavka/`.
Doc: [gp_extrema_modeller.md](gp_extrema_modeller.md) section MAVKA.

### Goal

`ila_code.ila` is the only implementation of the four phenomenological
models. The page keeps its own result object, its soft failures, and
its Plotly / export code.

### Current state

`models.py` is a rewrite, not a copy. It renames the functions, returns
NumPy arrays, requires six points inside `approx`, guards AP curvature
near zero, and wraps the fit in `ApproxFitResult`. `pipeline.fit_interval`
calls that rewrite. `figure.py` calls `model_curve`. The CLI path in
the fork does those jobs in `ila_ap.py` (`C4 < C5`, residual sigma,
`maxfev=100000`) and lets a fit exception abort the script.

### Boundary

| Stays in `skvo_veb/utils/mavka` | Calls `ila_code.ila` |
|---------------------------------|----------------------|
| `slice_interval_photometry` | `approx(..., maxfev=100000)` |
| Sparse window: fewer than 6 finite points returns `ok=False` and does not call `approx` | |
| AP with `abs(C2)` below `1e-30` returns `ok=False` with an explicit reason (upstream divides by C2) | `method_result(..., t_min, t_max)` |
| `C4 >= C5` check, residual RMS with divisor `n - n_params` | `f_AP_a`, `f_WSAP_a`, `f_WSL_a`, `f_A_a` for the drawn curve |
| `try` / `except` around the package call, so one bad interval becomes `ok=False` and the batch continues | |
| `ApproxFitResult` | |
| `figure.py`, `export.py`, review page, live slots, disk cache, stop flag, `config.py` | |

`ApproxFitResult` stays an app type. Do not add it to `ila.py`.

The `*_a` helpers return lists. The figure code converts them at the
boundary.

Successful ToMs must match the fork. The six-point rule and the C2
guard change only the failure card, which upstream does not produce in
that form.

### Do this

1. `pipeline.fit_interval` calls the package and fills `ApproxFitResult`.
2. `figure.py` evaluates the model through the `*_a` functions.
3. Delete the formula functions from `models.py`. Keep `ApproxFitResult`
   there, or move the dataclass to a small app module if `models.py`
   would otherwise be a misleading name. Do not leave a second copy of
   the formulas.
4. Pass `maxfev=100000` from the app, matching `ila_ap.py`.
5. Keep maxima refusal and `DEFAULT_METHOD = "WSAP"` in `config.py`.

### Exit

- `skvo_veb/tests/test_mavka_export.py`, `test_mavka_review_page.py`,
  and the MAVKA cases in `test_oc_step1.py` pass.
- One V405 Dra interval, method AP, gives the same TOM as the M2 golden
  file.
- A window with fewer than six points still yields a failed card and
  does not raise.
- An optimiser failure still yields a failed card and the rest of the
  batch continues.
- No module under `skvo_veb/` imports `ila_code.utils`.

### Non-goals

Changing the compact `.dat` layout, the review store, or the accordion
controls. Using photometric uncertainties (the page ignores them today).
Enabling maxima search.

---

## Ticket M6 — Citations, then agent skills on the stable import surface

**Repos:** both. **Depends on M5** for the citation half. The skill half
depends on M3 and should describe the package that M5 actually calls.

### Goal

A reader can see that the page uses the installable fork, and a later
agent in the fork reads the real function names.

### Citation half (this repo)

1. Shorten `skvo_veb/utils/mavka/NOTICE`. State that the algorithms are
   provided by the installed package `lc-approx` (MIT, Pyatnytskyy),
   fork [olgavoz1971/lc_approx](https://github.com/olgavoz1971/lc_approx)
   of [mpyat2/lc_approx](https://github.com/mpyat2/lc_approx). Keep the
   paper citations.
2. In [gp_extrema_modeller.md](gp_extrema_modeller.md), change the
   "vendored models (`models.py`)" wording so it names the package and
   the app modules that remain (`pipeline.py`, `export.py`, `figure.py`).
   Update the code-map row for MAVKA science.
3. Keep the accordion sentence that acknowledges Pyatnytskyy
   `lc_approx`. Point it at the fork the app installs.

### Skill half (the fork, after M3)

Write skills only once `import ila_code.ila` is the public surface.
Document `approx`, `method_result`, and the four model functions under
those names. Do not document `f_ap`, `model_curve`, `fit_interval`, or
`ApproxFitResult` as package API; those are the old host-app rewrite.

The fork README currently promises documentation and agent skills that
are not in the tree. This ticket is when they are written. Do not add
them during M3.

### Exit

NOTICE, the modeller doc, and the accordion agree with the import the
page uses. The fork skill names only `ila_code.ila` symbols.

### Non-goals

A second implementation under a friendlier package name. PyPI. Editing
the method bodies so the skill reads more nicely.
