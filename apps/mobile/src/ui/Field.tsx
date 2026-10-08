import { useState, type Ref } from "react";
import { StyleSheet, TextInput, View, type TextInputProps } from "react-native";
import { monoFont, radius, space, TOUCH, useTheme } from "../theme";
import { haptic } from "./motion";
import { Icon } from "./Icon";
import { PressableScale } from "./Pressable";
import { Text } from "./Text";

export type FieldProps = Omit<TextInputProps, "style"> & {
  label: string;
  /** A short line under the label: what to type. */
  hint?: string;
  /** Shown in red under the box and read out. The box turns red too. */
  error?: string | null;
  /** code: large, centred, monospaced capitals, for a shop code. */
  variant?: "text" | "code";
  ref?: Ref<TextInput>;
};

/** A labelled text box. All TextInput props pass through (value, onChangeText, keyboardType, and so on). */
export function Field({ label, hint, error, variant = "text", ref, onFocus, onBlur, ...input }: FieldProps) {
  const { colors: c } = useTheme();
  const [focused, setFocused] = useState(false);
  const border = error ? c.err : focused ? c.brand : c.line;
  return (
    <View style={styles.field}>
      <View>
        <Text variant="meta" tone="ink" strong>{label}</Text>
        {hint ? <Text variant="meta">{hint}</Text> : null}
      </View>
      <TextInput
        ref={ref}
        accessibilityLabel={label}
        accessibilityHint={hint}
        placeholderTextColor={c.placeholder}
        selectionColor={c.brand}
        autoCapitalize={variant === "code" ? "characters" : input.autoCapitalize}
        autoCorrect={variant === "code" ? false : input.autoCorrect}
        {...input}
        onFocus={(e) => { setFocused(true); onFocus?.(e); }}
        onBlur={(e) => { setFocused(false); onBlur?.(e); }}
        style={[styles.input, variant === "code" && styles.code, { color: c.ink, backgroundColor: c.card, borderColor: border }]}
      />
      {error ? <Text variant="meta" tone="err" strong accessibilityRole="alert" accessibilityLiveRegion="polite">{error}</Text> : null}
    </View>
  );
}

export type StepperProps = {
  /** What is being counted, for the screen reader and the visible label: "Copies". */
  label: string;
  value: number;
  onChange: (value: number) => void;
  /** Default 1. */
  min?: number;
  /** Default 100. */
  max?: number;
  disabled?: boolean;
};

/** A whole number with minus and plus buttons; the number can also be typed. Always stays between min and max. */
export function Stepper({ label, value, onChange, min = 1, max = 100, disabled = false }: StepperProps) {
  const { colors: c } = useTheme();
  // what is in the box while typing; null means "show the value"
  const [typing, setTyping] = useState<string | null>(null);
  const clamp = (n: number) => Math.min(max, Math.max(min, n));
  const set = (n: number) => { const next = clamp(n); if (next !== value) onChange(next); };
  const step = (by: number) => { setTyping(null); if (clamp(value + by) === value) haptic("warning"); else set(value + by); };
  const typed = (text: string) => {
    const digits = text.replace(/[^0-9]/g, "").slice(0, 3);
    setTyping(digits);
    if (digits !== "") set(Number(digits));
  };
  const side = (by: number, name: "minus" | "plus", says: string) => (
    <PressableScale
      accessibilityLabel={`${says} ${label.toLowerCase()}`} disabled={disabled || clamp(value + by) === value} onPress={() => step(by)}
      style={[styles.step, { backgroundColor: c.card, borderColor: c.line }, (disabled || clamp(value + by) === value) && styles.off]}
    >
      <Icon name={name} size={20} />
    </PressableScale>
  );
  return (
    <View style={styles.field}>
      <Text variant="meta" tone="ink" strong>{label}</Text>
      <View style={styles.stepper}>
        {side(-1, "minus", "Fewer")}
        <TextInput
          accessibilityLabel={label} accessibilityValue={{ min, max, now: value }} editable={!disabled} keyboardType="number-pad" inputMode="numeric" maxLength={3} selectTextOnFocus
          value={typing ?? String(value)} onChangeText={typed} onBlur={() => setTyping(null)} selectionColor={c.brand}
          style={[styles.input, styles.count, { color: c.ink, backgroundColor: c.card, borderColor: c.line }, disabled && styles.off]}
        />
        {side(1, "plus", "More")}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  field: { gap: 6 },
  input: { minHeight: TOUCH, paddingVertical: 10, paddingHorizontal: 14, borderWidth: 1.5, borderRadius: radius.control, fontSize: 16 },
  code: { fontFamily: monoFont, fontSize: 26, fontWeight: "700", letterSpacing: 4, textAlign: "center", paddingVertical: 14 },
  stepper: { flexDirection: "row", gap: space.sm },
  step: { width: 52, minHeight: TOUCH, borderWidth: 1, borderRadius: radius.control, alignItems: "center", justifyContent: "center" },
  count: { flex: 1, minWidth: 0, textAlign: "center", fontSize: 18, fontWeight: "700" },
  off: { opacity: 0.45 },
});
