# Animation recipe: images and augmentations

Names in backticks such as `cpc` are hook ids of working versions in the example decks.

- Embed source images with `<skill-dir>/scripts/embed_images.py` (data URIs). Use the paper's own figure image when possible (and say where it came from).
- Live transformations on one image: CSS filters (blur, hue/saturation, greyscale), Ken Burns crop, 3D flip, and canvas noise from a precomputed Gaussian table (`transforms`).
- Patches via `background-position` on a grid of divs (`cpc`).
- Precompute derived views offline when needed (e.g. Lab L and ab channels) and embed them.
- Images from data URIs can be drawn to a canvas and read back (noise, Lab channel splits); http(s) images would taint it.
- Emoji tiles stand in well for "other images" in a batch when the source has only one photo.
