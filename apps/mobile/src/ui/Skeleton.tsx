import { useEffect } from "react";
import type { DimensionValue, StyleProp, ViewStyle } from "react-native";
import Animated, { cancelAnimation, useAnimatedStyle, useSharedValue, withRepeat, withTiming } from "react-native-reanimated";
import { radius as radii, useTheme } from "../theme";
import { ease, useReducedMotion } from "./motion";

export type SkeletonProps = {
  /** Default: the whole width of the parent. */
  width?: DimensionValue;
  /** Default 16: one line of body text. */
  height?: number;
  /** Default 8. Use radius.card (16) when standing in for a card. */
  radius?: number;
  style?: StyleProp<ViewStyle>;
};

/**
 * A grey shape where something is about to appear. Give it the size of what is coming, so nothing jumps
 * when the real thing arrives. It breathes slowly; it never spins. Use it for the first load only.
 */
export function Skeleton({ width = "100%", height = 16, radius = radii.small, style }: SkeletonProps) {
  const { colors: c } = useTheme();
  const reduced = useReducedMotion();
  const breath = useSharedValue(1);
  useEffect(() => {
    if (reduced) return;
    breath.value = withRepeat(withTiming(0.5, { duration: 900, easing: ease }), -1, true);
    return () => cancelAnimation(breath);
  }, [reduced, breath]);
  const breathing = useAnimatedStyle(() => ({ opacity: breath.value }));
  return (
    <Animated.View
      accessibilityElementsHidden importantForAccessibility="no-hide-descendants"
      style={[{ width, height, borderRadius: radius, backgroundColor: c.line }, style, breathing]}
    />
  );
}
