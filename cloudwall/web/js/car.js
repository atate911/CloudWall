// A car's browser: Tesla's adds "Tesla/<software version>" to what it identifies as. ?mode=car tries the
// car's layout anywhere.
export const isCar = () => /\bTesla\/\S+/.test(navigator.userAgent) || new URLSearchParams(location.search).get("mode") === "car";
