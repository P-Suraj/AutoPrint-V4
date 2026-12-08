import type { ReactElement, ReactNode } from "react";
import { KeyboardAvoidingView, ScrollView, StyleSheet, View, type RefreshControlProps } from "react-native";
import { router } from "expo-router";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { StatusBar } from "expo-status-bar";
import { lift, radius, space, TOUCH, useTheme } from "../theme";
import { Hero } from "./Hero";
import { Icon } from "./Icon";
import { PressableScale } from "./Pressable";
import { Text } from "./Text";

export type ScreenProps = {
  children: ReactNode;
  /** Drawn above the content. Normally `<TopBar />`. With a `hero` it sits inside the navy band and scrolls with it. */
  topBar?: ReactNode;
  /** The navy band at the top: what the screen is about (a title, a shop, an order's code). The first child
   *  overlaps its lower edge, so lead with a card. */
  hero?: ReactNode;
  /** Pinned to the bottom above the keyboard and the gesture bar: the price and the main button. */
  footer?: ReactNode;
  /** Default true: the content scrolls. Set false for a screen that fills itself (the camera). */
  scroll?: boolean;
  /** Default true: 16 dp at the sides and a 16 dp gap between children. Set false to go edge to edge. */
  padded?: boolean;
  /** Pull to refresh: pass a `<RefreshControl />`. */
  refreshControl?: ReactElement<RefreshControlProps>;
  testID?: string;
};

/** The frame of every screen: background, safe area, optional scrolling, and room for the keyboard. */
const OVERLAP = 28;

export function Screen({ children, topBar, hero, footer, scroll = true, padded = true, refreshControl, testID }: ScreenProps) {
  const t = useTheme();
  const c = t.colors;
  const inset = useSafeAreaInsets();
  const bottom = Math.max(inset.bottom, space.lg);
  const body = [padded && styles.padded, !footer && { paddingBottom: bottom + space.lg }];
  const foot = footer ? (
    <View style={[styles.footer, { backgroundColor: c.card, borderTopColor: c.line, paddingBottom: bottom }, lift(t, 2)]}>{footer}</View>
  ) : null;

  if (hero) {
    return (
      <KeyboardAvoidingView behavior="padding" style={[styles.fill, { backgroundColor: c.bg }]} testID={testID}>
        <StatusBar style="light" />
        <ScrollView
          style={styles.fill} contentContainerStyle={[styles.grow, !footer && { paddingBottom: bottom + space.lg }]} refreshControl={refreshControl}
          keyboardShouldPersistTaps="handled" keyboardDismissMode="interactive" showsVerticalScrollIndicator={false}
        >
          <Hero top={inset.top} overlap={OVERLAP}>
            {topBar}
            {hero}
          </Hero>
          <View style={[styles.padded, styles.overlap]}>{children}</View>
        </ScrollView>
        {foot}
      </KeyboardAvoidingView>
    );
  }

  return (
    <KeyboardAvoidingView behavior="padding" style={[styles.fill, { backgroundColor: c.bg, paddingTop: inset.top }]} testID={testID}>
      {topBar ? <View style={styles.top}>{topBar}</View> : null}
      {scroll ? (
        <ScrollView
          style={styles.fill} contentContainerStyle={[styles.grow, body]} refreshControl={refreshControl}
          keyboardShouldPersistTaps="handled" keyboardDismissMode="interactive" showsVerticalScrollIndicator={false}
        >
          {children}
        </ScrollView>
      ) : (
        <View style={[styles.fill, body]}>{children}</View>
      )}
      {foot}
    </KeyboardAvoidingView>
  );
}

export type TopBarProps = {
  /** With a title the bar shows it; without one it shows the AutoPrint mark (the home screen). */
  title?: string;
  /** Show a back arrow. It goes back, or home when there is nothing to go back to (the app was opened by a link). */
  back?: boolean;
  /** One small thing at the right edge (an icon button, a status pill). */
  right?: ReactNode;
};

/** The top bar every screen draws for itself (the navigator's own headers are off). */
export function TopBar({ title, back = false, right }: TopBarProps) {
  const { colors: c } = useTheme();
  return (
    <View style={styles.bar}>
      {back ? (
        <PressableScale
          accessibilityLabel="Back" hitSlop={4} style={styles.back}
          onPress={() => (router.canGoBack() ? router.back() : router.replace("/"))}
        >
          <Icon name="arrow-left" size={22} />
        </PressableScale>
      ) : null}
      {title ? (
        <Text variant="heading" numberOfLines={1} style={styles.title}>{title}</Text>
      ) : (
        <View style={styles.brand}>
          <View style={[styles.mark, { backgroundColor: c.brand }]}><Icon name="printer" size={17} color="#ffffff" /></View>
          <Text variant="heading" accessibilityRole="header">AutoPrint</Text>
        </View>
      )}
      {right ? <View style={styles.right}>{right}</View> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1 },
  grow: { flexGrow: 1 },
  padded: { paddingHorizontal: space.screen, paddingTop: space.sm, gap: space.lg },
  top: { paddingHorizontal: space.screen },
  overlap: { marginTop: -OVERLAP },
  footer: {
    paddingHorizontal: space.screen, paddingTop: space.lg, gap: space.md, borderTopWidth: StyleSheet.hairlineWidth,
    borderTopLeftRadius: radius.card, borderTopRightRadius: radius.card,
  },
  bar: { minHeight: 56, flexDirection: "row", alignItems: "center", gap: space.sm },
  back: { width: TOUCH, height: TOUCH, marginLeft: -space.md, alignItems: "center", justifyContent: "center", borderRadius: radius.pill },
  title: { flex: 1 },
  brand: { flex: 1, flexDirection: "row", alignItems: "center", gap: space.sm },
  mark: { width: 30, height: 30, borderRadius: 9, alignItems: "center", justifyContent: "center" },
  right: { flexShrink: 0 },
});
