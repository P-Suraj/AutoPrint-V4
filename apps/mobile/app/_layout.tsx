// The frame around every screen: data cache, gestures, safe area, theme, and a stack without headers
// (each screen draws its own top bar with <TopBar />).
import { useEffect, useState } from "react";
import { AppState, Platform } from "react-native";
import { Stack } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { GestureHandlerRootView } from "react-native-gesture-handler";
import { SafeAreaProvider } from "react-native-safe-area-context";
import { QueryClient, QueryClientProvider, focusManager } from "@tanstack/react-query";
import { ApiError } from "../src/api";
import { ThemeProvider, useTheme } from "../src/theme";
import { useReducedMotion } from "../src/ui";

// Try again only when trying again can help: the network, or a server that was busy. A "no" from the server
// (not found, expired, not allowed) is an answer and is shown at once.
const worthRetrying = (e: unknown) => !(e instanceof ApiError) || e.code === "network" || e.status >= 500 || e.status === 429;

function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: (failures, error) => failures < 2 && worthRetrying(error),
        retryDelay: (attempt) => Math.min(1000 * 2 ** attempt, 8000),
        staleTime: 10_000,
        refetchOnWindowFocus: true,   // "focus" is the app coming back to the front (wired below)
        refetchOnReconnect: true,
      },
      mutations: { retry: false },    // sending, paying and cancelling are never repeated without the customer
    },
  });
}

function Frame() {
  const { colors, scheme } = useTheme();
  const reduced = useReducedMotion();
  return (
    <>
      <StatusBar style={scheme === "dark" ? "light" : "dark"} />
      <Stack
        screenOptions={{
          headerShown: false,
          contentStyle: { backgroundColor: colors.bg },
          animation: reduced ? "fade" : Platform.OS === "android" ? "slide_from_right" : "default",
          animationDuration: 280,
        }}
      />
    </>
  );
}

export default function RootLayout() {
  const [queryClient] = useState(makeQueryClient);
  useEffect(() => {
    if (Platform.OS === "web") return;
    const sub = AppState.addEventListener("change", (state) => focusManager.setFocused(state === "active"));
    return () => sub.remove();
  }, []);
  return (
    <GestureHandlerRootView style={{ flex: 1 }}>
      <SafeAreaProvider>
        <QueryClientProvider client={queryClient}>
          <ThemeProvider>
            <Frame />
          </ThemeProvider>
        </QueryClientProvider>
      </SafeAreaProvider>
    </GestureHandlerRootView>
  );
}
