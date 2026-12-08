// The files in this folder are COPIES of the website's. This test fails when a copy and its original differ
// in anything but import lines, so a fix made on one side cannot be forgotten on the other.
import { existsSync, readFileSync } from "fs";
import { join } from "path";

const WEB = join(__dirname, "../../../web/src");
const withoutImports = (path: string) =>
  readFileSync(path, "utf8").replace(/\r\n/g, "\n").split("\n").filter((line) => !/^\s*import\s/.test(line)).join("\n").trimEnd();

describe("shared logic is the same code as the website", () => {
  it.each(["estimate.ts", "shopCode.ts"])("%s", (name) => {
    const web = join(WEB, name);
    const mobile = join(__dirname, name);
    if (!existsSync(web)) throw new Error(`apps/web/src/${name} is missing. It is the original of apps/mobile/src/shared/${name}.`);
    if (withoutImports(mobile) !== withoutImports(web)) {
      throw new Error(
        `apps/mobile/src/shared/${name} and apps/web/src/${name} have drifted apart.\n` +
        `They must be the same code (only import lines may differ). Copy the newer one over the other, ` +
        `keep each side's import lines, and run both test suites (apps/web: npm test, apps/mobile: npx jest).`,
      );
    }
  });
});
