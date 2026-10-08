// Home: the way into a shop (type its code, scan its sign, or tap one used before) and the way back to an order
// this phone sent. The model is the website's home page (apps/web/src/pages/HomePage.tsx), same words where they fit.
import { useCallback, useState } from "react";
import { View } from "react-native";
import { router, useFocusEffect } from "expo-router";
import { useQueries, useQueryClient } from "@tanstack/react-query";
import { forgetOrder, forgetShop, savedOrders, savedShops, type SavedOrder, type SavedShop } from "../src/store";
import { space } from "../src/theme";
import { Button, Screen, Text, TopBar } from "../src/ui";
import { CodeEntry } from "../src/home/CodeEntry";
import { ORDERS_KEY, checkOrder, orderKey } from "../src/home/orders";
import { HowItWorks, OrderRow, Section, ShopRow } from "../src/home/rows";

type Kept = { shops: SavedShop[]; orders: SavedOrder[] };

export default function Home() {
  const queryClient = useQueryClient();
  // null until the phone's storage has answered (a few milliseconds): nothing is drawn for the lists before that,
  // so someone with shops and orders never sees the first-time screen flash by.
  const [kept, setKept] = useState<Kept | null>(null);

  // Every time the screen comes to the front: read the lists again and ask the server about each order again.
  useFocusEffect(useCallback(() => {
    let alive = true;
    void Promise.all([savedShops(), savedOrders()]).then(([shops, orders]) => { if (alive) setKept({ shops, orders }); });
    void queryClient.invalidateQueries({ queryKey: ORDERS_KEY });
    return () => { alive = false; };
  }, [queryClient]));

  const saved = kept?.orders ?? [];
  const seen = useQueries({ queries: saved.map((o) => ({ queryKey: orderKey(o.id), queryFn: () => checkOrder(o.id), retry: 1 })) });
  // an order the server no longer has is not shown (checkOrder has already dropped it from the phone)
  const orders = saved.map((order, i) => ({ order, seen: seen[i] })).filter((o) => o.seen?.data !== "gone");
  const shops = kept?.shops ?? [];

  const dropShop = (code: string) => {
    setKept((k) => k && { ...k, shops: k.shops.filter((s) => s.code !== code) });
    void forgetShop(code);
  };
  const dropOrder = (id: string) => {
    setKept((k) => k && { ...k, orders: k.orders.filter((o) => o.id !== id) });
    void forgetOrder(id);
  };

  return (
    <Screen topBar={<TopBar />} testID="home">
      <View style={{ gap: space.xs }}>
        <Text variant="title">Print from your phone</Text>
        <Text tone="muted">Send a PDF to the shop, see the price, and collect your pages at the counter.</Text>
      </View>

      {orders.length > 0 ? (
        <Section title={orders.length === 1 ? "Your order" : "Your orders"}>
          {orders.map(({ order, seen: s }) => (
            <OrderRow
              key={order.id} order={order} view={s?.data === "gone" ? undefined : s?.data} failed={!!s?.isError}
              onOpen={() => router.push(`/o/${order.id}`)} onRemove={() => dropOrder(order.id)}
            />
          ))}
        </Section>
      ) : null}

      {shops.length > 0 ? (
        <Section title="Your shops">
          {shops.map((shop) => (
            <ShopRow key={shop.code} shop={shop} onOpen={() => router.push(`/s/${shop.code}`)} onForget={() => dropShop(shop.code)} />
          ))}
        </Section>
      ) : null}

      <CodeEntry label={shops.length > 0 ? "Another shop" : "Shop code"} />

      {kept && shops.length === 0 && orders.length === 0 ? <HowItWorks /> : null}

      {__DEV__ ? <Button variant="link" label="Design gallery" onPress={() => router.push("/gallery")} /> : null}
    </Screen>
  );
}
