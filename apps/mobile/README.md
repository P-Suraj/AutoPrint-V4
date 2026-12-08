# AutoPrint customer app (Android first, iPhone later)

Expo SDK 57, React Native, TypeScript, Expo Router. Runs in Expo Go: no custom native code.
The plan is in `Mobile app/MOBILE_APP_PLAN.md`. State and evidence are in `docs/IMPLEMENTATION_STATUS.md`.

## Run it on a phone (Expo Go)

1. Install **Expo Go** from Google Play on the phone.
2. Phone and PC on the same Wi-Fi.
3. In PowerShell:
   ```
   cd F:\Projects\AutoPrint-V4\apps\mobile
   npx expo start
   ```
4. Open Expo Go and scan the QR code shown in the terminal. If the phone cannot connect (some routers block it),
   stop and run `npx expo start --tunnel` instead.

By default the app talks to the live site, `https://autoprint-v4.vercel.app`.

## Point it at a server on this PC

Create `apps/mobile/.env.local` (not committed) with the PC's Wi-Fi address (`ipconfig`, "IPv4 Address"):

```
EXPO_PUBLIC_API_URL=http://192.168.1.23:8000
```

Then `npx expo start --clear`. The server must listen on the network, not only on `127.0.0.1`
(`uvicorn ... --host 0.0.0.0 --port 8000`), and Windows Firewall must allow port 8000 on private networks.
`scripts/run_local_demo.py` starts the API on `127.0.0.1` only, so a phone cannot reach it as it is today.

## Checks

```
npx tsc --noEmit
npx jest
npx expo export --platform web     (the web build is only a way to look at screens on the PC)
npx expo-doctor
```

## Layout

```
app/                 one file per screen (Expo Router). _layout.tsx holds the providers.
  index.tsx          home            /            
  s/[code].tsx       shop            /s/TST001    autoprint://s/TST001
  o/[orderId].tsx    order           /o/{id}      autoprint://o/{id}
  scan.tsx           scan a sign     /scan
src/
  api.ts             the only place that talks to the server (typed from contracts/clients/ts/schema.d.ts)
  store.ts           order secrets (SecureStore), recent shops and sent orders (AsyncStorage)
  theme.ts           colours, type, spacing, motion
  shared/            COPIES of apps/web/src/estimate.ts and shopCode.ts. drift.test.ts fails if they differ.
  pay/PayCard.tsx    the optional "Pay ₹X with UPI" (H-33): GET /v1/pay/{id}, opens the UPI app, records nothing
  ui/                the building blocks. Import from "src/ui" only. Hero.tsx is the navy band at the top of a screen.
```

## Rules for screens

- Release steps and store text: `docs/MOBILE_APP_RELEASE.md`.
- Every screen is `<Screen topBar={<TopBar ... />}>...</Screen>`; pass `hero={...}` for the navy band (its first child overlaps the band's edge, so lead with a card). Children are spaced by the Screen; do not add margins.
- Text only through `<Text variant=...>`. Colours only from `useTheme().colors`. Spacing only from `space`.
- Server data through TanStack Query (`useQuery`, `useMutation`) calling `api.*`. No other state library.
- An error is shown as `<Note tone="error">{errorMessage(e)}</Note>` where it happened. No alerts, no toasts.
- First load shows `Skeleton` in the shape of what is coming. No spinners except inside a `Button`.
- Motion: `PressableScale` or `Button` for presses, `FadeInUp` for something that has just arrived. Transform and
  opacity only, 140 to 280 ms, and the helpers already switch off for reduced motion.
- Words: plain short sentences, no exclamation marks, no em dashes, no emoji. "Sent to printer", never "Printed".
- Never log an order secret, an upload address or a payment address.
