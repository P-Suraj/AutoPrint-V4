// The one celebrated moment: a green disc settles in with a tick, and a single ring spreads out and fades.
// About half a second, once, on the UI thread. With reduced motion it is simply there.
import { useEffect } from "react";
import { StyleSheet, View } from "react-native";
import Animated, { useAnimatedStyle, useSharedValue, withDelay, withSpring, withTiming } from "react-native-reanimated";
import { useTheme } from "../theme";
import { Icon } from "./Icon";
import { ease, useReducedMotion } from "./motion";

export function SuccessMark({ size = 56 }: { size?: number }) {
  const { colors: c } = useTheme();
  const reduced = useReducedMotion();
  const disc = useSharedValue(reduced ? 1 : 0);
  const ring = useSharedValue(reduced ? 1 : 0);
  useEffect(() => {
    if (reduced) return;
    disc.value = withSpring(1, { damping: 14, stiffness: 180, mass: 0.8 });
    ring.value = withDelay(120, withTiming(1, { duration: 700, easing: ease }));
  }, [reduced, disc, ring]);
  const discStyle = useAnimatedStyle(() => ({ opacity: Math.min(1, disc.value * 1.5), transform: [{ scale: 0.6 + 0.4 * disc.value }] }));
  const ringStyle = useAnimatedStyle(() => ({ opacity: reduced ? 0 : 0.5 * (1 - ring.value), transform: [{ scale: 1 + 0.8 * ring.value }] }));
  const round = { width: size, height: size, borderRadius: size / 2 };
  return (
    <View style={[styles.box, round]} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
      <Animated.View style={[StyleSheet.absoluteFill, round, { borderWidth: 2, borderColor: c.ok }, ringStyle]} />
      <Animated.View style={[styles.box, round, { backgroundColor: c.ok }, discStyle]}>
        <Icon name="check" size={size * 0.5} color="#ffffff" />
      </Animated.View>
    </View>
  );
}

const styles = StyleSheet.create({
  box: { alignItems: "center", justifyContent: "center" },
});
