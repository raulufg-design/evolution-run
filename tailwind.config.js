/** F1 (Fase 3, 2026-12-19): Tailwind compilado local, sem runtime de CDN.
 * O scanner le o texto integral das duas paginas PT que usavam o Play CDN
 * (inclui os literais de classe dentro do JS inline do quiz embutido).
 * Mexeu em venda.html ou index.html? Rode: python3 build_site_css.py
 * A trava e tests/test_f1_css_compilado.py. */
/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./venda.html", "./index.html"],
  theme: {
    extend: {},
  },
  plugins: [],
};
