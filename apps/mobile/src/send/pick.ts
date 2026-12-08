// The phone's own file picker, asked for PDFs only. The picker copies each file into the app's cache, so the
// uploader can read it from disk whatever kind of address the file had before.
import * as DocumentPicker from "expo-document-picker";
import { File } from "expo-file-system";
import type { Picked } from "./logic";

/** The size of a file the picker did not measure, or null when it cannot be read. */
function sizeOnDisk(uri: string): number | null {
  try {
    const size = new File(uri).size;
    return typeof size === "number" && Number.isFinite(size) ? size : null;
  } catch { return null; }
}

/** The files the customer chose, or null when the picker was closed without choosing. */
export async function pickPdfs(): Promise<Picked[] | null> {
  const result = await DocumentPicker.getDocumentAsync({ type: "application/pdf", multiple: true, copyToCacheDirectory: true });
  if (result.canceled) return null;
  return result.assets.map((a) => ({
    uri: a.uri,
    name: a.name || "document.pdf",
    size: typeof a.size === "number" ? a.size : sizeOnDisk(a.uri),
    mimeType: a.mimeType ?? null,
  }));
}
