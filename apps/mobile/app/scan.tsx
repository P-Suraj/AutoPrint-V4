// Scan the QR code on a shop's sign, then open that shop. The camera is asked for here and nowhere else.
import { useCallback, useEffect, useRef, useState } from "react";
import { Linking, Platform, StyleSheet, View } from "react-native";
import { router, useIsFocused } from "expo-router";
import { CameraView, useCameraPermissions } from "expo-camera";
import { parseShopSign } from "../src/home/shopSign";
import { radius, space, TOUCH, useTheme } from "../src/theme";
import { Button, Card, FadeInUp, Icon, Note, PressableScale, Screen, Text, TopBar, haptic } from "../src/ui";

const WRONG_SIGN_MS = 4000;
const goHome = () => (router.canGoBack() ? router.back() : router.replace("/"));

/** Four corners to aim with. Nothing moves. */
function Frame() {
  const { colors: c } = useTheme();
  const corner = { borderColor: c.onBrand };
  return (
    <View pointerEvents="none" style={styles.aim}>
      <View style={styles.frame}>
        <View style={[styles.corner, styles.tl, corner]} />
        <View style={[styles.corner, styles.tr, corner]} />
        <View style={[styles.corner, styles.bl, corner]} />
        <View style={[styles.corner, styles.br, corner]} />
      </View>
    </View>
  );
}

export default function Scan() {
  const { colors: c } = useTheme();
  const focused = useIsFocused();
  const [permission, requestPermission] = useCameraPermissions();
  const [answered, setAnswered] = useState(false);     // the system's question has been answered on this visit
  const [torch, setTorch] = useState(false);
  const [wrong, setWrong] = useState(false);
  const leaving = useRef(false);
  const lastWrong = useRef<string | null>(null);
  const wrongTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const ask = useCallback(() => {
    void requestPermission().catch(() => undefined).finally(() => setAnswered(true));
  }, [requestPermission]);

  // Ask once, by itself, only when the phone has never been asked. After a "no" the customer decides (buttons below).
  const asked = useRef(false);
  useEffect(() => {
    if (!permission || permission.granted || asked.current) return;
    if (permission.status === "undetermined" && permission.canAskAgain) { asked.current = true; ask(); }
  }, [permission, ask]);

  useEffect(() => () => clearTimeout(wrongTimer.current), []);

  const onScanned = useCallback(({ data }: { data: string }) => {
    if (leaving.current) return;
    const code = parseShopSign(data);
    if (code) {
      leaving.current = true;                           // the camera keeps reporting the same sign: go once
      haptic("success");
      router.replace(`/s/${code}`);
      return;
    }
    if (lastWrong.current !== data) { lastWrong.current = data; haptic("warning"); }
    setWrong(true);
    clearTimeout(wrongTimer.current);
    wrongTimer.current = setTimeout(() => { lastWrong.current = null; setWrong(false); }, WRONG_SIGN_MS);
  }, []);

  const granted = !!permission?.granted;
  const refused = !!permission && !granted && (answered || permission.status !== "undetermined" || !permission.canAskAgain);

  if (refused) {
    return (
      <Screen topBar={<TopBar back title="Scan the shop's sign" />} testID="scan-refused">
        <FadeInUp>
          <Card>
            <View style={[styles.badge, { backgroundColor: c.sunken }]}><Icon name="camera-off" size={22} tone="muted" /></View>
            <Text variant="heading">The camera is off</Text>
            <Text tone="muted">AutoPrint uses the camera only to read the QR code on a shop's sign.</Text>
            <Button variant="primary" fullWidth label="Type the code instead" onPress={goHome} />
            {permission.canAskAgain
              ? <Button fullWidth label="Allow the camera" icon="camera" onPress={ask} />
              : Platform.OS !== "web" ? <Button fullWidth label="Open settings" icon="settings" onPress={() => void Linking.openSettings().catch(() => undefined)} /> : null}
          </Card>
        </FadeInUp>
      </Screen>
    );
  }

  const light = granted && Platform.OS !== "web" ? (
    <PressableScale
      accessibilityRole="switch" accessibilityState={{ checked: torch }} accessibilityLabel="Light"
      accessibilityHint="Turns the phone's light on or off, for a dark counter" onPress={() => setTorch((t) => !t)}
      style={[styles.torch, { backgroundColor: torch ? c.brandSoft : "transparent" }]}
    >
      <Icon name={torch ? "zap" : "zap-off"} size={20} tone={torch ? "brand" : "ink"} />
    </PressableScale>
  ) : undefined;

  return (
    <Screen
      scroll={false} padded={false} testID="scan"
      topBar={<TopBar back title="Scan the shop's sign" right={light} />}
      footer={
        <>
          {/* the same room for either line, so the camera does not change size when the words do */}
          <View style={styles.says}>
            {wrong
              ? <Note tone="warn" testID="wrong-sign">That is not an AutoPrint shop sign.</Note>
              : <Text align="center" tone="muted">Point the camera at the QR code on the shop's sign.</Text>}
          </View>
          <Button variant="link" fullWidth label="Type the code instead" onPress={goHome} />
        </>
      }
    >
      <View style={[styles.camera, { backgroundColor: c.sunken }]}>
        {granted && focused ? (
          <CameraView
            style={StyleSheet.absoluteFill} facing="back" enableTorch={torch}
            barcodeScannerSettings={{ barcodeTypes: ["qr"] }} onBarcodeScanned={onScanned}
          />
        ) : null}
        {granted ? <Frame /> : null}
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  camera: { flex: 1, overflow: "hidden" },
  aim: { position: "absolute", top: 0, right: 0, bottom: 0, left: 0, alignItems: "center", justifyContent: "center" },
  frame: { width: "66%", maxWidth: 280, aspectRatio: 1 },
  corner: { position: "absolute", width: 36, height: 36 },
  tl: { top: 0, left: 0, borderTopWidth: 3, borderLeftWidth: 3, borderTopLeftRadius: radius.card },
  tr: { top: 0, right: 0, borderTopWidth: 3, borderRightWidth: 3, borderTopRightRadius: radius.card },
  bl: { bottom: 0, left: 0, borderBottomWidth: 3, borderLeftWidth: 3, borderBottomLeftRadius: radius.card },
  br: { bottom: 0, right: 0, borderBottomWidth: 3, borderRightWidth: 3, borderBottomRightRadius: radius.card },
  torch: { width: TOUCH, height: TOUCH, alignItems: "center", justifyContent: "center", borderRadius: radius.pill, marginRight: -space.sm },
  says: { minHeight: 48, justifyContent: "center" },
  badge: { width: 44, height: 44, borderRadius: radius.control, alignItems: "center", justifyContent: "center" },
});
