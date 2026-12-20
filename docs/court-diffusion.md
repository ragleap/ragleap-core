# AI court mathematics: diffusion and spread ranges

Status: **library only, nothing calls it yet** (part of issue #1977, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/diffusion.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Rough physical estimates of how far a substance spreads: the length scale of diffusion after a time, the concentration at a distance and time after an instantaneous release, and the largest area a liquid spill can cover. Each result is a range with its formula, its inputs with their sources and its assumptions, worded "under these assumptions the calculation gives".

## What it does not do

It does not name a cause, a person or a match; a qualified human expert signs anything that does (#1996). It makes no claim about harm to people or the environment. A diffusion length is a scale, not an edge: material is found beyond it. The point-source solution is an idealisation: real releases take time, have a size, meet walls and currents, and many substances react, settle, evaporate or are absorbed. Air and water movement usually spreads material much faster than molecular diffusion, so a diffusivity for that is an effective value and its interval must say so. No diffusivity table is pinned: no published table was verified for this slice, so the caller supplies D with its source. `spill_radius` is a bounding sketch, not a spill model: the caller supplies the minimum film thickness with its source, and terrain, absorption and evaporation are left out. No film thickness table is pinned. It does not cover fire, decay, epidemics or the time for a concentration to reach a level yet.

## Inputs and exact bounds

Every input is an interval `{low, high, unit, source}`, checked with the same code as `core/court/calculus.py`: whole numbers, fractions or decimals written as text, never a float, because a float is not exact. The source is a caller's reference, not a verified one.

Bounds stay exact fractions until the last step, then are rounded outward to 12 significant digits, so the printed low is at or below the exact value and the printed high at or above it. Square roots are bounded with exact integer square roots. pi is bounded by two exact fractions 10^-60 apart (60 decimal places, checked in the tests against Machin's formula). Exponentials are computed with 60 digits and widened.

Units: diffusivity in `m^2/s`, `cm^2/s`, `mm^2/s` or `um^2/s`; time in `s`, `min`, `h` or `day`; volume in `m^3`, `L`, `mL`, `cm^3` or `gal` (the US gallon, 231 cubic inches exactly); distance in `m`, `km`, `cm`, `mm`, `mi`, `yd`, `ft`, `in` or `nmi`. Length, time and mass use the exact factors in `core/court/dimensions.py`.

## Functions

## diffusion_length

`diffusion_length(diffusivity, time, convention)` gives the length range L = sqrt(c * D * t). The `convention` says which length is meant:

| convention | c | meaning |
|---|---|---|
| `rms_1d` (default) | 2 | root mean square displacement along one axis; the sigma of the one-dimensional Gaussian |
| `rms_2d` | 4 | root mean square distance in a plane |
| `rms_3d` | 6 | root mean square distance in space |
| `erfc` | 4 | the length 2 sqrt(D t) in C = C0 erfc(x / (2 sqrt(D t))), for a constant surface concentration |

Sources for the conventions: Einstein (1905) for <x^2> = 2 D t along one axis; MIT OpenCourseWare 1.061 Transport Processes in the Environment (Nepf, fall 2008), chapter 3, writes the cloud size as sigma = sqrt(2 D t); Crank, The Mathematics of Diffusion (2nd edition, 1975), for the erfc solution (the section was not checked against a copy). The result gives the range in metres, the exact range of L^2, the convention and its meaning, the formula and the inputs with their sources.

## point_source_concentration

`point_source_concentration(mass, diffusivity, distance, time, dims)` gives the concentration range C = M / (4 pi D t)^(dims/2) * exp(-r^2 / (4 D t)), the Gaussian solution of Fick's second law for an instantaneous release in an infinite, uniform, still medium with one constant D. `dims` is 1, 2 or 3 (3 unless given):

- `dims` 3: `mass` is the mass or amount released at a point, in `kg`, `g`, `lb`, `oz`, `mol` or `mmol`.
- `dims` 2: `mass` is per unit length of a line source, for example `g/m`.
- `dims` 1: `mass` is per unit area of a plane source, for example `g/m^2`. For a release that fills the cross-section of a corridor or pipe, divide the mass by the cross-section area.

The result is always per cubic metre, `kg/m^3` or `mol/m^3`. `distance` may start at 0. At a fixed distance the concentration rises and then falls in D * t, with its peak at D * t = r^2 / (2 * dims). So the high bound uses the smallest distance and the D * t in range closest to that peak, and the low bound uses the largest distance and the smaller of the two end values of D * t; the bounds hold for every combination of values in the intervals. The result also gives the range of times at which the concentration at that distance peaks. An exponent r^2 / (4 D t) above 10000 is capped: the low bound is then 0, the high bound uses exp(-10000) and `exponent_capped` is true.

## spill_radius

`spill_radius(volume, thickness)` gives the largest area A = V / h that a volume V of liquid can cover as a film no thinner than h, and the radius r = sqrt(A / pi) of a circle with that area. `volume` and `thickness` are intervals; the area range is V low / h high to V high / h low, in square metres, with the exact range alongside, and the radius range is in metres. The thickness is the caller's minimum film thickness for this liquid and surface, with its source. The area bound holds for any shape while the whole volume stays on the surface as a film at least that thick. The radius is only the radius of a circle with that area: slopes, gutters, cracks and drains can carry liquid far beyond it. Absorption, evaporation and clean-up remove liquid, and a spill still spreading covers less. It makes no claim about harm to people or the environment.

## Limits

Interval bounds written in at most 400 characters and of at most 5000 bits each, numerator and denominator together (`forensics.MAX_NUMBER_TEXT` and the bit limit that `core/court/intervals.py` applies), exponents capped at 10000, 12 significant digits in printed bounds and 60 digits for exponentials and for pi.

## Error codes

`bad_interval`, `bad_bounds`, `bad_source`, `bounds_too_large`, `bad_unit`, `not_positive`, `negative_distance`, `bad_convention` and `bad_dims`.
