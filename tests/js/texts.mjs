// The texts of the page for tests; importing this file loads the German ones.
import { readFileSync } from "node:fs";

import { useTexts } from "../../frontend/js/i18n.js";

/** Content of a language file. */
export const textsOf = (code) => JSON.parse(readFileSync(new URL(`../../frontend/i18n/${code}.json`, import.meta.url), "utf8"));

useTexts(textsOf("de"));
