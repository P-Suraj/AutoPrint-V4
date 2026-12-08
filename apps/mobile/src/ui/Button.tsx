import { ActivityIndicator, Platform, StyleSheet, View } from "react-native";
import { radius, space, TOUCH, useTheme } from "../theme";
import { Icon, type IconName } from "./Icon";
import { PressableScale } from "./Pressable";
import { Text } from "./Text";

export type ButtonProps = {
  label: string;
  onPress?: () => void;
  /** primary: the one main action of a screen (filled). quiet: any other action (outlined). danger: cancel or remove. link: text only. */
  variant?: "primary" | "quiet" | "danger" | "link";
  /** Shows a spinner, keeps the label, and ignores presses. */
  loading?: boolean;
  disabled?: boolean;
  /** Stretch to the width of the parent. The main action of a screen usually is. */
  fullWidth?: boolean;
  /** lg is the tall one (54 dp) for the main action at the bottom of a screen. */
  size?: "md" | "lg";
  icon?: IconName;
  /** Only when the label alone would not make sense to a screen reader. */
  accessibilityLabel?: string;
  testID?: string;
};

export function Button({ label, onPress, variant = "quiet", loading = false, disabled = false, fullWidth = false, size = "md", icon, accessibilityLabel, testID }: ButtonProps) {
  const t = useTheme();
  const c = t.colors;
  const off = disabled || loading;
  // the main action glows faintly in its own blue, the way a good checkout button does
  const glow = variant === "primary" && size === "lg" && !off && t.scheme === "light" && Platform.OS !== "web"
    ? { shadowColor: c.brand, shadowOpacity: 0.32, shadowRadius: 14, shadowOffset: { width: 0, height: 8 }, elevation: 4 } : null;
  const tone = variant === "primary" ? "onBrand" : variant === "danger" ? "err" : variant === "link" ? "brand" : "ink";
  const ink = { onBrand: c.onBrand, err: c.err, brand: c.brandInk, ink: c.ink }[tone];
  const surface =
    variant === "primary" ? { backgroundColor: c.brand, borderColor: c.brand }
    : variant === "link" ? { backgroundColor: "transparent", borderColor: "transparent" }
    : t.onHero ? { backgroundColor: "rgba(255,255,255,0.10)", borderColor: "rgba(255,255,255,0.22)" }
    : { backgroundColor: c.card, borderColor: c.line };
  return (
    <PressableScale
      onPress={onPress}
      disabled={off}
      accessibilityLabel={accessibilityLabel ?? label}
      accessibilityState={{ busy: loading }}
      testID={testID}
      style={[styles.base, size === "lg" && styles.lg, variant === "link" && styles.link, surface, fullWidth ? styles.full : styles.hug, glow, off && styles.off]}
    >
      {loading ? <ActivityIndicator size="small" color={ink} /> : icon ? <Icon name={icon} size={18} color={ink} /> : null}
      <View style={styles.label}>
        <Text tone={tone} strong align="center" style={size === "lg" && styles.lgText}>{label}</Text>
      </View>
    </PressableScale>
  );
}

const styles = StyleSheet.create({
  base: {
    minHeight: TOUCH, paddingVertical: 10, paddingHorizontal: space.lg, borderRadius: radius.control, borderWidth: 1,
    flexDirection: "row", alignItems: "center", justifyContent: "center", gap: space.sm,
  },
  lg: { minHeight: 56, paddingHorizontal: space.xl },
  lgText: { fontSize: 17 },
  link: { paddingHorizontal: space.sm },
  full: { alignSelf: "stretch" },
  hug: { alignSelf: "flex-start" },
  off: { opacity: 0.5 },
  label: { flexShrink: 1 },
});
