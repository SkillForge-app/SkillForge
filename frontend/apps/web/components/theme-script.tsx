export const themeStorageKey = "skillforge-theme";

// Runs while the browser parses <head>, before the first paint, on every page: the saved theme, or
// the system one when nothing is saved. It sets what the theme toggle sets (data-theme and .dark).
export const themeScript = `(function(){var d=document.documentElement,t=null;
try{t=window.localStorage.getItem("${themeStorageKey}")}catch(e){}
if(t!=="light"&&t!=="dark"){try{t=window.matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light"}catch(e){t="light"}}
d.setAttribute("data-theme",t);d.classList.toggle("dark",t==="dark")})()`;

/** Put this in the root layout's <head>; <html> needs suppressHydrationWarning. */
export default function ThemeScript() {
  return <script dangerouslySetInnerHTML={{ __html: themeScript }} />;
}
