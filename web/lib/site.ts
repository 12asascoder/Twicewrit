export const REPO = "https://github.com/12asascoder/Twicewrit";
/** True in the GitHub Pages copy, which has no API, sign-in or database behind it. */
export const PAGES = !!process.env.NEXT_PUBLIC_PAGES;
export const DEMO: [string, string] = PAGES ? ["Run the full demo", `${REPO}#quick-start`] : ["Open the full demo", "/login"];
