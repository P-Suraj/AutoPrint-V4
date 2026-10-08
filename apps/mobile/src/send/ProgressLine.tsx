import { useEffect } from "react";
import { StyleSheet, View } from "react-native";
import Animated, { useAnimatedStyle, useSharedValue, withTiming } from "react-native-reanimated";
import { motion, radius, useTheme } from "../theme";
import { timing, useReducedMotion } from "../ui";

/**
 * The thin line under a file while it uploads. It keeps its 3 dp of room when hidden, so nothing below
 * moves when the upload ends. Only a transform is animated.
 */
export function ProgressLine({ fraction, shown, label }: { fraction: number; shown: boolean; label: string }) {
  const { colors: c } = useTheme();
  const reduced = useReducedMotion();
  const x = useSharedValue(fraction);
  useEffect(() => {
    x.value = reduced ? fraction : withTiming(fraction, timing(motion.fast));
  }, [fraction, reduced, x]);
  const fill = useAnimatedStyle(() => ({ transform: [{ scaleX: x.value }] }));
  if (!shown) return <View style={styles.track} />;
  return (
    <View
      accessible accessibilityRole="progressbar" accessibilityLabel={label}
      accessibilityValue={{ min: 0, max: 100, now: Math.round(fraction * 100) }}
      style={[styles.track, { backgroundColor: c.sunken }]}
    >
      <Animated.View style={[styles.fill, { backgroundColor: c.brand }, fill]} />
    </View>
  );
}

const styles = StyleSheet.create({
  track: { height: 3, borderRadius: radius.pill, overflow: "hidden" },
  fill: { flex: 1, borderRadius: radius.pill, transformOrigin: "left center" },
});
