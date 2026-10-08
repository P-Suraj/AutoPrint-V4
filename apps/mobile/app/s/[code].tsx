// The shop screen: /s/TST001. One screen takes the customer from choosing PDFs to a sent order.
// Each file uploads in the background while its settings are chosen; the price is at the bottom all the time.
// The rules are in src/send/logic.ts, the server calls in src/send/useSendOrder.ts.
import { useCallback, useEffect } from "react";
import { StyleSheet, View } from "react-native";
import { router, useLocalSearchParams } from "expo-router";
import { useQuery } from "@tanstack/react-query";
import { ApiError, api, errorMessage, type Schemas } from "../../src/api";
import { normalizeShopCode } from "../../src/shared/shopCode";
import { rememberShop } from "../../src/store";
import { space, useTheme } from "../../src/theme";
import { Button, Card, FadeInUp, Icon, Note, Screen, Text, TopBar, haptic } from "../../src/ui";
import { FileCard } from "../../src/send/FileCard";
import { MAX_FILES, counted } from "../../src/send/logic";
import { PriceFooter } from "../../src/send/PriceFooter";
import { ShopHead, ShopSkeleton, payLine } from "../../src/send/ShopHead";
import { useSendOrder } from "../../src/send/useSendOrder";

const UNKNOWN = "This shop code is not recognised.";
const CLOSED = "This shop is not taking orders right now.";
const OFFLINE = "The shop's printer computer looks offline. You can still send your file; it will wait for the shop.";
const goHome = () => router.replace("/");

// A different shop code is a different visit: nothing chosen for one shop may leak into another.
export default function Shop() {
  const { code: raw } = useLocalSearchParams<{ code: string }>();
  const { code, valid } = normalizeShopCode(raw ?? "");
  if (!valid) return <Problem message={UNKNOWN} />;
  return <ShopLoader key={code} code={code} />;
}

/** The shop could not be shown: say why, with a way back. */
function Problem({ message, onRetry, retrying }: { message: string; onRetry?: () => void; retrying?: boolean }) {
  return (
    <Screen topBar={<TopBar back />}>
      <Card>
        <Text variant="heading">{onRetry ? "Could not open the shop" : "Shop not found"}</Text>
        <Note tone="error">{message}</Note>
        {onRetry ? <Button variant="primary" fullWidth label="Try again" loading={retrying} onPress={onRetry} /> : null}
        <Button variant={onRetry ? "quiet" : "primary"} fullWidth label={onRetry ? "Type a shop code" : "Try another shop code"} onPress={goHome} />
      </Card>
    </Screen>
  );
}

function ShopLoader({ code }: { code: string }) {
  const shop = useQuery({ queryKey: ["shop", code], queryFn: () => api.getShop(code) });
  const rates = useQuery({ queryKey: ["shop-rates", code], queryFn: () => api.getRates(code) });
  const found = shop.data;
  useEffect(() => {
    if (found) void rememberShop({ code: found.code, name: found.name });
  }, [found?.code, found?.name]);   // eslint-disable-line react-hooks/exhaustive-deps

  if (!found) {
    if (shop.isError) {
      const unknown = shop.error instanceof ApiError && shop.error.code === "shop_not_found";
      return <Problem message={errorMessage(shop.error)} onRetry={unknown ? undefined : () => void shop.refetch()} retrying={shop.isFetching} />;
    }
    return <Screen topBar={<TopBar back />}><ShopSkeleton /></Screen>;
  }
  if (rates.isPending && found.accepting_orders) return <Screen topBar={<TopBar back />}><ShopSkeleton /></Screen>;
  // A shop with no price list cannot be sent to. Any other trouble reading it only costs the estimate.
  const noPrices = rates.error instanceof ApiError && rates.error.code === "no_rate_card";
  return <ShopFlow shop={found} rates={rates.data ?? null} noPrices={noPrices} />;
}

function ShopFlow({ shop, rates, noPrices }: { shop: Schemas["ShopPublic"]; rates: Schemas["RateCardPublic"] | null; noPrices: boolean }) {
  const { colors: c } = useTheme();
  const onSent = useCallback((orderId: string) => {
    haptic("success");
    router.replace(`/o/${orderId}`);
  }, []);
  const send = useSendOrder({ shopCode: shop.code, shopName: shop.name, shopColour: shop.color_available !== false, rates, onSent });
  const { files } = send;
  const live = counted(files);
  const single = files.length === 1;

  // Closed, and nothing chosen yet: say so and offer nothing else.
  if (!shop.accepting_orders && files.length === 0) {
    return (
      <Screen topBar={<TopBar back />}>
        <View>
          <Text variant="eyebrow">Print at</Text>
          <Text variant="title">{shop.name}</Text>
        </View>
        <Note tone="warn">{CLOSED}</Note>
        <Button fullWidth label="Try another shop code" onPress={goHome} />
      </Screen>
    );
  }

  return (
    <Screen
      topBar={<TopBar back />}
      footer={files.length > 0 ? (
        <PriceFooter
          stage={send.stage} checks={send.checks} totals={send.totals} quote={send.quote} hasRates={rates !== null} pay={payLine(shop)}
          working={send.working} error={send.sendError} onPrice={send.seePrice} onSend={send.sendToShop}
        />
      ) : undefined}
    >
      <ShopHead shop={shop} colourOk={send.colourOk} />
      {shop.accepting_orders ? null : <Note tone="warn">{CLOSED}</Note>}
      {shop.agent_online ? null : <Note tone="warn">{OFFLINE}</Note>}

      {noPrices ? (
        <Note tone="warn" title="This shop has not set its prices yet.">Nothing can be sent to it until it does.</Note>
      ) : files.length === 0 ? (
        <>
          {send.notice ? <Note tone="error">{send.notice}</Note> : null}
          <Card>
            <View style={styles.empty}>
              <View style={[styles.mark, { backgroundColor: c.brandSoft }]}><Icon name="upload" size={24} tone="brand" /></View>
              <Text variant="heading" align="center">Your files</Text>
              <Text variant="meta" align="center">Pick one or more PDFs from your phone. You see the price before anything is sent.</Text>
            </View>
            <Button variant="primary" size="lg" fullWidth icon="file-plus" label="Choose a PDF" onPress={send.choose} />
          </Card>
        </>
      ) : (
        <>
          {files.map((f) => (
            <FadeInUp key={f.key}>
              <FileCard
                file={f} single={single} open={single || send.openKey === f.key} colourOk={send.colourOk} rates={rates}
                exactPaise={f.documentId ? send.exactPaise.get(f.documentId) : undefined} locked={send.working === "send"}
                onOpen={send.open} onRemove={send.remove} onRetry={send.retry} onOptions={send.setOptions}
                onSomePages={send.setSomePages} onSameForAll={send.sameForAll}
              />
            </FadeInUp>
          ))}
          {send.notice ? <Note tone="error">{send.notice}</Note> : null}
          {live.length < MAX_FILES ? (
            <Button fullWidth icon="file-plus" label="Add another PDF" disabled={send.working === "send"} onPress={send.choose} />
          ) : null}
        </>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  empty: { alignItems: "center", gap: space.sm, paddingVertical: space.sm },
  mark: { width: 56, height: 56, borderRadius: 28, alignItems: "center", justifyContent: "center", marginBottom: space.xs },
});
