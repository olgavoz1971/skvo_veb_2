# Characteristic curve

Page path: `/cc` (locally `http://127.0.0.1:8051/igebc/cc`). Not listed in the
navbar. Open that URL directly.

This page is a self-contained photographic-plate tool. Each plate (one row)
gets its own characteristic curve: catalogue magnitude of comparison stars
versus the instrumental reading on that plate. The fitted polynomial converts
the variable-star reading on the same plate into a magnitude.

Sample files: [char_curve_samples/standards.dat](char_curve_samples/standards.dat)
and [char_curve_samples/measurements.dat](char_curve_samples/measurements.dat).

## What the two files are

**Standards** are stars of known magnitude that also appear on the plate.
**Measurements** are the raw readings (iris photometer, density, or similar)
for every star on every plate, including the variable. Column names of the
measurement table, except `jd`, are star names. They must match the names in
the standards file exactly. The variable star is a measurement column that is
**not** in the standards file, so it does not enter the fit.

The fit is `mag_std = polynomial(measurement)`. Larger iris-style readings
mean a brighter star (smaller magnitude), so the curve slopes down. The plot
reverses the magnitude axis (bright at the top).

## File formats

Whitespace-separated text. First row is a header. No comment lines.

Standards, two columns (header names are ignored; column 1 is the star name,
column 2 is the catalogue magnitude):

```text
name     mag
s01        8.72
s02        9.15
```

Measurements: column `jd` (Julian date, numeric) plus one numeric column per
star. Missing readings are a single hyphen `-`. Every data value must be
numeric; star names live only in the header.

```text
jd s01 s02 var
2435120.387 74.37 69.76 51.67
2435125.371 74.66 70.36 -
```

The sample `measurements.dat` has six plates. Plate `2435122.356` has a bad
`s04` reading (outlier at 65.41; the others on that row sit near 58). The last
plate has `-` for `s09`.

## Walk-through with the sample files

1. Open `/cc` (locally `/igebc/cc`).
2. **Upload standards** and choose `docs/char_curve_samples/standards.dat`.
3. **Upload measurements** and choose `docs/char_curve_samples/measurements.dat`.
   The table fills; the Column dropdown defaults to `s01` (first star after
   `jd`). Change it to `var`.
4. Click a table row. That plate's comparison stars become the scatter plot.
5. Set **Polynomial degree** to 2 (degree 1 is usable; 2 matches these samples).
6. On plate `2435122.356`, click the `s04` outlier and leave **On point click**
   on `delete` so it drops out of the fit. `duplicate` copies a point and
   gives it extra weight.
7. **Calculate var** writes one converted magnitude into the results table.
   Repeat for the other rows.
8. **Download var** writes the collected variable-star points.
   **Download row** converts every star on the selected plate (including
   standards) through the current fit.

The `std` box is the residual scatter of the current fit. The `distance`
column is how far a reading lies outside the range of the standards used in
that fit (zero if it is inside the calibration interval).

## Expected variable magnitudes in the sample

These are the values planted in the simulation. After a degree-2 fit, and
after deleting `s04` on the third plate, **Calculate var** should recover
them to about 0.02 mag.

| jd         | true mag |
|------------|----------|
| 2435120.387 | 11.05   |
| 2435121.401 | 11.31   |
| 2435122.356 | 11.58   |
| 2435123.412 | 11.22   |
| 2435124.398 | 10.94   |
| 2435125.371 | 11.10   |
