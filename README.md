# skvo_veb_2

This repository contains a modernised revision of the IGEBC portal codebase. The application is a stateless Dash web application designed for astronomical data processing, visualisation, and lightcurve analysis (including TESS and Gaia data).

## Key Features

- **Page-by-Page Revision**: Re-implemented systematically to ensure clean separation between the frontend (UI, layouts, callbacks) and backend (scientific computations, Astropy, data processing).
- **AI-Assisted Development**: Developed and refactored with the assistance of AI agents, ensuring adherence to modern coding standards, robust error handling, and modular architecture.
- **Optimised Caching**: Utilises a thread-safe shared server-side caching engine (`flask_caching`) to store retrieved public astronomical data centrally, reducing external API load.

## Architecture

The project strictly separates concerns:
- `skvo_veb/pages/`: Frontend layout modules and presentation logic.
- `skvo_veb/utils/`: Pure scientific computations, numerical methods, and data query wrappers.
- `skvo_veb/assets/`: Custom CSS, styling, and static UI assets.
- `deployment/`: Configuration files for production environments.

## Getting Started

1. Clone a release tag and set up a virtual environment (Python 3.10, the
   version the requirements were frozen with):
   ```bash
   git clone --branch v0.2.0 https://github.com/olgavoz1971/skvo_veb_2.git
   cd skvo_veb_2
   python3.10 -m venv .venv
   source .venv/bin/activate
   ```
2. Install the dependencies:
   ```bash
   pip install -r requirements.txt
   ```
   This installs everything, including ``volightcurve``, ``lc_discovery`` and
   ``aladin_lite_react_component`` by tag; no other install step is needed.
   The app reads its settings (caches, Redis, database, name resolver) from
   environment variables or a ``.env`` file in this folder, which is not part
   of the repository.

   Two lines are released. ``v0.2.0`` writes the annotation of the light-curve
   annotation proposal. ``v0.1.1`` writes the annotation of the IVOA Note
   *Time Series: Annotation of light curves in VOTable* (Nebot et al. 2023);
   it is frozen. Each needs its own virtual environment.

   **Development:** to edit the libraries beside this app, install them
   editable instead: copy ``requirements-local.txt.example`` →
   ``requirements-local.txt`` (gitignored), adjust the paths, and run
   ``pip install -r requirements-local.txt``. An editable install keeps the
   version it had when it was installed: reinstall it after a version change.

3. Run the application in debug mode:
   ```bash
   python main.py
   ```
