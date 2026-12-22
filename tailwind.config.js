/** F1 (Fase 3, 2026-12-19): Tailwind compilado local, sem runtime de CDN.
 * O scanner le o texto integral das paginas PT da vitrine
 * (inclui os literais de classe dentro do JS inline do quiz embutido).
 * Mexeu em venda.html, gerar.html ou vertente.html?
 * Rode: python3 build_site_css.py
 * A trava e tests/test_f1_css_compilado.py. */
/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./venda.html", "./gerar.html", "./vertente.html"],
  theme: {
    extend: {},
  },
  plugins: [],
};
