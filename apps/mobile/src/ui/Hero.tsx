// The navy band at the top of a screen: a deep gradient, two faint rings, and a soft blue glow. Everything inside
// is drawn for it (white text, translucent surfaces) through `OnHero`, so the same building blocks work there.
// Static: nothing here moves, so it costs one draw.
import type { ReactNode } from "react";
import { StyleSheet, View } from "react-native";
import Svg, { Circle, Defs, LinearGradient, RadialGradient, Rect, Stop } from "react-native-svg";
import { OnHero, radius, space, useTheme } from "../theme";

export type HeroProps = {
  children: ReactNode;
  /** Room at the top for the status bar (the safe-area inset). */
  top: number;
  /** Room at the bottom for the cards that overlap the band's edge. */
  overlap?: number;
};

export function Hero({ children, top, overlap = 0 }: HeroProps) {
  const { colors: c } = useTheme();
  return (
    <View testID="hero">
      {/* the colour above the band, for the pull past the top of a scroll */}
      <View style={[styles.above, { backgroundColor: c.hero }]} />
      <View style={[styles.band, { backgroundColor: c.hero, paddingTop: top, paddingBottom: space.xl + overlap }]}>
      <Svg style={StyleSheet.absoluteFill} width="100%" height="100%" pointerEvents="none">
        <Defs>
          <LinearGradient id="hero-fill" x1="0" y1="0" x2="1" y2="1">
            <Stop offset="0" stopColor={c.hero} />
            <Stop offset="1" stopColor={c.heroEdge} />
          </LinearGradient>
          <RadialGradient id="hero-glow" cx="0.15" cy="1" r="0.7">
            <Stop offset="0" stopColor="#3b78ff" stopOpacity="0.35" />
            <Stop offset="1" stopColor="#3b78ff" stopOpacity="0" />
          </RadialGradient>
        </Defs>
        <Rect width="100%" height="100%" fill="url(#hero-fill)" />
        <Rect width="100%" height="100%" fill="url(#hero-glow)" />
        <Circle cx="92%" cy="24" r="150" stroke="#ffffff" strokeOpacity="0.06" strokeWidth="1.5" fill="none" />
        <Circle cx="92%" cy="24" r="220" stroke="#ffffff" strokeOpacity="0.04" strokeWidth="1.5" fill="none" />
      </Svg>
      <OnHero>
        <View style={styles.inner}>{children}</View>
      </OnHero>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  band: { overflow: "hidden", borderBottomLeftRadius: radius.hero, borderBottomRightRadius: radius.hero },
  above: { position: "absolute", left: 0, right: 0, top: -1000, height: 1000 },
  inner: { paddingHorizontal: space.screen, gap: space.lg },
});
