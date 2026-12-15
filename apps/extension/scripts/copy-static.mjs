// Copies manifest and pages next to the compiled scripts; dist/ is the unpacked extension.
import { cpSync, mkdirSync } from "node:fs";

mkdirSync("dist", { recursive: true });
cpSync("static", "dist", { recursive: true });
