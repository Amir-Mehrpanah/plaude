/* Images as data URIs (works from file:// and keeps canvases untainted).
   Fill with: python3 <skill>/scripts/embed_images.py assets/images.js name=path/to/img.jpg ...
   Use in HTML as <img data-img="name">, in JS as IMG.name. */
window.IMG = window.IMG || {};
