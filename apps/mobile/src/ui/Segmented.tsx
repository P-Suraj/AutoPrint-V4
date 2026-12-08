import { useEffect, useState } from "react";
import { Pressable, StyleSheet, View } from "react-native";
import Animated, { useAnimatedStyle, useSharedValue, withTiming } from "react-native-reanimated";
import { motion, radius, TOUCH, useTheme } from "../theme";
import { haptic, timing, useReducedMotion } from "./motion";
import { Text } from "./Text";

export type SegmentedOption<T extends string> = { value: T; label: string; /** A small second line: a price, "not available". */ hint?: string };

export type SegmentedProps<T extends string> = {
  /** What is being chosen, for the screen reader and the visible label: "Colour". */
  label: string;
  value: T;
  /** Two or three choices. */
  options: SegmentedOption<T>[];
  onChange: (value: T) => void;
  /** The choice cannot be made right now: still readable, plainly not pressable. */
  disabled?: boolean;
  /** Hide the visible label (the screen reader still gets it). */
  hideLabel?: boolean;
};

const PAD = 4;

/** Two or three choices side by side as large touch targets. The thumb slides to the chosen one. */
export function Segmented<T extends string>({ label, value, options, onChange, disabled = false, hideLabel = false }: SegmentedProps<T>) {
  const { colors: c } = useTheme();
  const reduced = useReducedMotion();
  const index = Math.max(0, options.findIndex((o) => o.value === value));
  const [width, setWidth] = useState(0);
  const slot = width > 0 ? (width - PAD * 2 - PAD * (options.length - 1)) / options.length : 0;
  const x = useSharedValue(0);
  const target = index * (slot + PAD);
  useEffect(() => {
    x.value = reduced ? target : withTiming(target, timing(motion.base));
  }, [target, reduced, x]);
  const thumb = useAnimatedStyle(() => ({ transform: [{ translateX: x.value }] }));
  return (
    <View style={styles.wrap}>
      {hideLabel ? null : <Text variant="meta" tone="ink" strong>{label}</Text>}
      <View
        accessibilityRole="radiogroup" accessibilityLabel={label}
        onLayout={(e) => setWidth(e.nativeEvent.layout.width)}
        style={[styles.trough, { backgroundColor: c.sunken }, disabled && styles.off]}
      >
        {slot > 0 ? <Animated.View style={[styles.thumb, { width: slot, backgroundColor: c.raised }, thumb]} /> : null}
        {options.map((o) => {
          const on = o.value === value;
          return (
            <Pressable
              key={o.value} disabled={disabled} style={styles.option}
              accessibilityRole="radio" accessibilityState={{ checked: on, disabled }} accessibilityLabel={o.hint ? `${o.label}, ${o.hint}` : o.label}
              onPress={() => { if (!on) { haptic("light"); onChange(o.value); } }}
            >
              <Text strong tone={on ? "ink" : "muted"} align="center" numberOfLines={1}>{o.label}</Text>
              {o.hint ? <Text variant="meta" tone={on ? "brand" : "muted"} align="center" style={styles.hint}>{o.hint}</Text> : null}
            </Pressable>
          );
        })}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: 6 },
  trough: { flexDirection: "row", gap: PAD, padding: PAD, borderRadius: 14 },
  thumb: { position: "absolute", top: PAD, bottom: PAD, left: PAD, borderRadius: radius.control - 2 },
  option: { flex: 1, minHeight: TOUCH - PAD * 2 + 4, paddingVertical: 8, paddingHorizontal: 6, alignItems: "center", justifyContent: "center" },
  hint: { fontSize: 13, lineHeight: 17 },
  off: { opacity: 0.55 },
});
