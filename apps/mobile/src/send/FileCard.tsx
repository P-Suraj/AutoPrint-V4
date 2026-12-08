// One chosen file: its name, how far its upload is, what it costs and (when open) how it is to be printed.
// Memoised, and it works its own estimate out, so a progress tick on one file draws that card only.
import { memo, useMemo, useState } from "react";
import { StyleSheet, View } from "react-native";
import type { Options, Rates } from "../shared/estimate";
import { radius, space, TOUCH, useTheme } from "../theme";
import { Button, Card, FadeInUp, Field, Icon, Money, Note, PressableScale, Segmented, Stepper, Text } from "../ui";
import { checkFile, fileSize, pagesText, priceWith, rateWith, summary, type SendFile } from "./logic";
import { ProgressLine } from "./ProgressLine";

export type FileCardProps = {
  file: SendFile;
  /** The only file of the order: its settings are always shown. */
  single: boolean;
  open: boolean;
  colourOk: boolean;
  rates: Rates | null;
  /** The server's price for this file, while the exact price holds. */
  exactPaise: number | undefined;
  /** The order is being sent: nothing may change under it. */
  locked: boolean;
  onOpen: (key: string) => void;
  onRemove: (key: string) => void;
  onRetry: (key: string) => void;
  onOptions: (key: string, change: Partial<Options>) => void;
  onSomePages: (key: string, some: boolean) => void;
  onSameForAll: (key: string) => void;
};

function statusLine(f: SendFile): string {
  const size = fileSize(f.size);
  switch (f.status) {
    case "waiting": return `${size} · Waiting to upload`;
    case "uploading": return `${size} · Uploading ${Math.round(f.progress * 100)}%`;
    case "checking": return `${size} · Checking the file`;
    case "ready": return `${size} · ${pagesText(f.pageCount ?? 0)}`;
    case "failed": return `${size} · Not uploaded`;
    case "rejected": return f.size > 0 ? `${size} · Cannot be printed` : "Cannot be printed";
  }
}

export const FileCard = memo(function FileCard({
  file, single, open, colourOk, rates, exactPaise, locked, onOpen, onRemove, onRetry, onOptions, onSomePages, onSameForAll,
}: FileCardProps) {
  const { colors: c } = useTheme();
  const [askedForRange, setAskedForRange] = useState(false);
  const check = useMemo(() => checkFile(file, rates), [file, rates]);
  const { key, opts } = file;
  const wrong = file.status === "failed" || file.status === "rejected";
  const settable = file.status !== "rejected";
  const showSettings = settable && (single || open);
  const paise = exactPaise ?? (rates && check.state === "ok" ? check.estimate.amountPaise : null);
  // What this file would cost with one setting changed. Until it can be priced the line shows the rate a side,
  // so the line is there from the start and nothing jumps under the thumb when the page count arrives.
  const hint = (change: Partial<Options>) => priceWith(file, change, rates) ?? rateWith(opts, change, rates) ?? undefined;

  const head = (
    <View style={styles.head}>
      <View style={[styles.badge, { backgroundColor: wrong ? c.errSoft : c.brandSoft }]}>
        <Icon name={wrong ? "alert-circle" : "file-text"} size={20} tone={wrong ? "err" : "brand"} />
      </View>
      <View style={styles.grow}>
        <Text strong numberOfLines={1} ellipsizeMode="middle">{file.name}</Text>
        <Text variant="meta">{statusLine(file)}</Text>
        {settable && !showSettings ? <Text variant="meta">{summary(opts)}</Text> : null}
      </View>
      {paise !== null && !wrong ? <Money paise={paise} strong /> : null}
      {settable && !showSettings ? <Icon name="chevron-down" tone="muted" /> : null}
    </View>
  );

  return (
    <Card testID={`file-${key}`}>
      {settable && !showSettings ? (
        <PressableScale
          accessibilityLabel={`Print settings for ${file.name}`} accessibilityHint={summary(opts)} accessibilityState={{ expanded: false }}
          onPress={() => onOpen(key)} style={styles.press}
        >
          {head}
        </PressableScale>
      ) : head}
      <ProgressLine fraction={file.progress} shown={file.status === "uploading" || file.status === "checking"} label={`Uploading ${file.name}`} />

      {wrong ? (
        <>
          <Note tone="error">{file.error ?? "Something went wrong. Please try again."}</Note>
          <View style={styles.actions}>
            {file.status === "failed" ? <Button label="Try again" icon="refresh-cw" accessibilityLabel={`Try again: ${file.name}`} onPress={() => onRetry(key)} /> : null}
            <Button label="Remove" icon="trash-2" accessibilityLabel={`Remove ${file.name}`} onPress={() => onRemove(key)} />
          </View>
        </>
      ) : null}

      {showSettings ? (
        <>
          {colourOk ? (
            <Segmented
              label="Colour" disabled={locked} value={opts.color ? "color" : "bw"} onChange={(v) => onOptions(key, { color: v === "color" })}
              options={[{ value: "bw", label: "Black and white", hint: hint({ color: false }) }, { value: "color", label: "Colour", hint: hint({ color: true }) }]}
            />
          ) : null}
          <Segmented
            label="Sides" disabled={locked} value={opts.duplex ? "duplex" : "simplex"} onChange={(v) => onOptions(key, { duplex: v === "duplex" })}
            options={[{ value: "simplex", label: "One side", hint: hint({ duplex: false }) }, { value: "duplex", label: "Both sides", hint: hint({ duplex: true }) }]}
          />
          <Stepper label="Copies" disabled={locked} value={opts.copies} min={1} max={100} onChange={(copies) => onOptions(key, { copies })} />
          <Segmented
            label="Pages" disabled={locked} value={file.somePages ? "some" : "all"}
            onChange={(v) => { setAskedForRange(v === "some"); onSomePages(key, v === "some"); }}
            options={[{ value: "all", label: "All pages" }, { value: "some", label: "Some pages" }]}
          />
          {file.somePages ? (
            <FadeInUp>
              <Field
                label="Which pages" hint="For example 1-3, 5" placeholder={file.pageCount ? `1-${file.pageCount}` : "1-3, 5"}
                value={opts.pageRange ?? ""} onChangeText={(text) => onOptions(key, { pageRange: text || null })}
                error={check.state === "bad" ? check.problem : null}
                editable={!locked} autoFocus={askedForRange} autoCapitalize="none" autoCorrect={false} maxLength={120}
              />
            </FadeInUp>
          ) : null}
          {file.status === "failed" && single ? null : (
            <View style={styles.actions}>
              {single ? null : <Button variant="link" label="Use these settings for all files" disabled={locked} onPress={() => onSameForAll(key)} />}
              {file.status === "failed" ? null : (
                <Button label="Remove" icon="trash-2" accessibilityLabel={`Remove ${file.name}`} disabled={locked} onPress={() => onRemove(key)} />
              )}
            </View>
          )}
        </>
      ) : null}
    </Card>
  );
});

const styles = StyleSheet.create({
  head: { flexDirection: "row", alignItems: "center", gap: space.md },
  press: { minHeight: TOUCH, justifyContent: "center" },
  badge: { width: 40, height: 40, borderRadius: radius.control, alignItems: "center", justifyContent: "center" },
  grow: { flex: 1, minWidth: 0 },
  actions: { flexDirection: "row", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: space.sm },
});
