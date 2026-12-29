// NEXT_PUBLIC_PAGES=1 builds the static copy for GitHub Pages (.github/workflows/pages.yml)
export default {
  devIndicators: false,
  ...(process.env.NEXT_PUBLIC_PAGES && { output: "export", basePath: "/Twicewrit" }),
};
