// The main action of the home screen: type the shop's code. The moment the code is complete the shop is looked up;
// found, the app goes there by itself. "No such shop" and "could not ask" are different answers and say so in place.
import { useCallback, useEffect, useRef, useState } from "react";
import { Keyboard, StyleSheet, View } from "react-native";
import { router, useFocusEffect } from "expo-router";
import { useQuery } from "@tanstack/react-query";
import { ApiError, api, errorMessage } from "../api";
import { normalizeShopCode } from "../shared/shopCode";
import { rememberShop } from "../store";
import { space, useTheme } from "../theme";
import { Button, Card, FadeInUp, Field, Icon, Note, Skeleton, Text, haptic } from "../ui";

export const CODE_SHAPE = "A shop code is three letters and three numbers, like ABC123. It is on the sign at the counter.";

export function CodeEntry({ label = "Shop code" }: { label?: string }) {
  const { colors: c } = useTheme();
  const [text, setText] = useState("");
  const [asked, setAsked] = useState(false);          // "go" was pressed on the keyboard before the code was complete
  const { code, valid } = normalizeShopCode(text);

  // One try: the answer (or the lack of one) is shown at once, with a button to try again.
  const lookup = useQuery({ queryKey: ["home", "shop", code], queryFn: () => api.getShop(code), enabled: valid, retry: false });
  const found = valid ? lookup.data : undefined;
  const failed = valid && !lookup.isFetching ? lookup.error : null;
  const unknown = failed instanceof ApiError && failed.code === "shop_not_found";

  // Leave once for a code; typing anything, or coming back to this screen, makes it possible again.
  const leftFor = useRef<string | null>(null);
  useEffect(() => {
    if (!found || leftFor.current === code) return;
    leftFor.current = code;
    haptic("success");
    Keyboard.dismiss();
    void rememberShop({ code, name: found.name }).then(() => router.push(`/s/${code}`));
  }, [found, code]);

  useEffect(() => { if (failed) haptic("warning"); }, [failed]);

  // Coming back from the shop: an empty box, so the same code is not followed a second time by itself.
  useFocusEffect(useCallback(() => () => { leftFor.current = null; setText(""); setAsked(false); }, []));

  const wrongShape = code.length > 6 || (code.length === 6 && !valid) || (asked && !valid);
  return (
    <Card testID="code-entry">
      <Field
        label={label} hint="Three letters and three numbers, on the sign at the counter." variant="code" placeholder="ABC123"
        value={text} maxLength={10} autoComplete="off" spellCheck={false} returnKeyType="go" enterKeyHint="go"
        onChangeText={(t) => { leftFor.current = null; setAsked(false); setText(t.toUpperCase()); }}
        onSubmitEditing={() => setAsked(true)}
        error={wrongShape ? CODE_SHAPE : null}
      />
      {valid && lookup.isFetching && !found ? (
        <View accessible accessibilityRole="progressbar" accessibilityLabel={`Looking for shop ${code}`} style={styles.line}>
          <Skeleton width={22} height={22} radius={11} />
          <Skeleton width="56%" height={18} />
        </View>
      ) : null}
      {found ? (
        <FadeInUp style={styles.line}>
          <View style={[styles.tick, { backgroundColor: c.ok }]}><Icon name="check" size={14} tone="onBrand" /></View>
          <Text strong style={styles.grow}>{found.name}</Text>
        </FadeInUp>
      ) : null}
      {failed ? (
        <FadeInUp style={styles.stack}>
          <Note tone="error">{errorMessage(failed)}</Note>
          {unknown ? null : <Button label="Try again" icon="refresh-cw" onPress={() => void lookup.refetch()} />}
        </FadeInUp>
      ) : null}
      <Button fullWidth icon="camera" label="Scan the shop's sign" onPress={() => router.push("/scan")} />
    </Card>
  );
}

const styles = StyleSheet.create({
  line: { flexDirection: "row", alignItems: "center", gap: space.sm, minHeight: 24 },
  stack: { gap: space.md },
  grow: { flex: 1 },
  tick: { width: 22, height: 22, borderRadius: 11, alignItems: "center", justifyContent: "center" },
});
