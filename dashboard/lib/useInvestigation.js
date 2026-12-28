import { useCallback, useEffect, useReducer, useRef } from "react";
import { liveStreamUrl, streamUrl } from "./api";
import { initialState, reducer } from "./investigationReducer";

// Every event name in the contract except "error", which is handled separately below.
const EVENT_NAMES = ["live_phase", "run_started", "step_started", "tool_call", "suspect_update", "step_finished", "final_answer", "done"];

// A hook that opens an event stream, feeds every event into the reducer, and gives back
// { state, start (replay a saved run), startLive (break the shop for real), stop, clear }.
export function useInvestigation() {
  const [state, dispatch] = useReducer(reducer, initialState);
  const sourceRef = useRef(null); // the open connection, if any
  const finishedRef = useRef(false); // true once the stream ended in a normal way

  const closeConnection = useCallback(() => {
    if (sourceRef.current) sourceRef.current.close();
    sourceRef.current = null;
  }, []);

  const open = useCallback((url) => {
    closeConnection();
    finishedRef.current = false;
    dispatch({ type: "reset" });

    const source = new EventSource(url);
    sourceRef.current = source;

    EVENT_NAMES.forEach((name) => {
      source.addEventListener(name, (message) => {
        dispatch({ type: "event", name, data: JSON.parse(message.data) });
        if (name === "done") {
          finishedRef.current = true;
          source.close(); // without this the browser would reconnect by itself and start everything again
        }
      });
    });

    // The word "error" means two different things for an EventSource:
    //  - our own error event from the server: it carries data (a message to show)
    //  - the browser's connection error: it carries no data (the server is down, or it refused the request)
    // Either way we close the stream: a reconnect of a live stream would break the shop a second time.
    source.addEventListener("error", (message) => {
      if (message.data) {
        dispatch({ type: "event", name: "error", data: JSON.parse(message.data) });
      } else if (!finishedRef.current) {
        dispatch({ type: "failed", message: "Could not reach the backend. Is it running on port 8100?" });
      }
      finishedRef.current = true;
      source.close();
    });
  }, [closeConnection]);

  const start = useCallback((scenarioId, version, speed) => open(streamUrl(scenarioId, version, speed)), [open]);
  const startLive = useCallback((failureId, version) => open(liveStreamUrl(failureId, version)), [open]);

  const stop = useCallback(() => {
    if (sourceRef.current) dispatch({ type: "stopped" });
    closeConnection();
  }, [closeConnection]);

  const clear = useCallback(() => {
    closeConnection();
    dispatch({ type: "clear" });
  }, [closeConnection]);

  useEffect(() => closeConnection, [closeConnection]); // close the connection when the page is left

  return { state, start, startLive, stop, clear };
}
