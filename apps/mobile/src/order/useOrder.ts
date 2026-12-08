// The order, kept fresh. The website's pace: every few seconds, quicker at the printer, slower after a long wait
// for the shop; through connection trouble it keeps the last good view and tries again more and more slowly; a
// final order, or a plain "no" from the server, is asked for no more. While the app is in the background nothing
// is asked (the query client is told about focus in app/_layout.tsx) and it asks at once when the app is seen again.
import { useRef } from "react";
import { useQuery, type Query } from "@tanstack/react-query";
import { ApiError, api } from "../api";
import { isFinal, isPassing, pollEvery, retryEvery, POLL_MS, type Order } from "./logic";

export type OrderState = {
  order: Order | undefined;
  /** The order cannot be shown (any more): a definite answer from the server. */
  gone: ApiError | null;
  /** The last try did not get through; the screen keeps trying by itself. */
  stale: boolean;
  refresh: () => Promise<unknown>;
};

export function useOrder(orderId: string, secret: string | null | undefined): OrderState {
  const opened = useRef(Date.now());
  const failures = useRef(0);          // tries in a row that did not get through

  // a final order, or an answer that will not change: nothing more to ask
  const finished = (q: Query<Order, Error>) => {
    if (q.state.status === "error") return !isPassing(q.state.error);
    return !!q.state.data && isFinal(q.state.data);
  };

  const q = useQuery<Order, Error>({
    queryKey: ["order", orderId],
    enabled: !!secret,
    queryFn: async () => {
      try {
        const o = await api.getOrder(orderId, secret as string);
        failures.current = 0;
        return o;
      } catch (e) {
        failures.current += 1;
        throw e instanceof ApiError ? e : new ApiError("unknown", "Something went wrong.");
      }
    },
    retry: false,                      // the pace below is the retrying: one try at a time, slower each time
    staleTime: 0,
    refetchInterval: (query) => {
      if (query.state.status === "error") return isPassing(query.state.error) ? retryEvery(failures.current) : false;
      const o = query.state.data;
      return o ? pollEvery(o, Date.now() - opened.current) : POLL_MS;
    },
    refetchOnWindowFocus: (query) => !finished(query),
    refetchOnReconnect: (query) => !finished(query),
  });

  const error = q.error instanceof ApiError ? q.error : null;
  const gone = q.isError && !isPassing(q.error) ? (error ?? new ApiError("unknown", "Something went wrong.")) : null;
  return {
    order: gone ? undefined : q.data,
    gone,
    // `failures` covers the moment a first load is being tried again (the query is "pending" then, not "error")
    stale: !gone && (q.isError || failures.current > 0),
    refresh: () => (secret ? q.refetch() : Promise.resolve()),
  };
}
