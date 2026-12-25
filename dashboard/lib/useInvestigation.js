import { useCallback, useEffect, useReducer, useRef } from "react";
import { streamUrl } from "./api";
import { initialState, reducer } from "./investigationReducer";

// Every event name in the contract except "error", which is handled separately below.
const EVENT_NAMES = ["run_started", "step_started", "tool_call", "suspect_update", "step_finished", "final_answer", "done"];

// A hook that opens the live stream, feeds every event into the reducer, and gives back { state, start, stop }.
export function useInvestigation() {
  const [state, dispatch] = useReducer(reducer, initialState);
  const sourceRef = useRef(null); // the open connection, if any
  const finishedRef = useRef(false); // true once the stream ended in a normal way

  const closeConnection = useCallback(() => {
    if (sourceRef.current) sourceRef.current.close();
    sourceRef.current = null;
  }, []);

  const start = useCallback((scenarioId, version, speed) => {
    closeConnection();
    finishedRef.current = false;
    dispatch({ type: "reset" });

    const source = new EventSource(streamUrl(scenarioId, version, speed));
    sourceRef.current = source;

    EVENT_NAMES.forEach((name) => {
      source.addEventListener(name, (message) => {
        dispatch({ type: "event", name, data: JSON.parse(message.data) });
        if (name === "done") {
          finishedRef.current = true;
          source.close(); // without this the browser would reconnect by itself and replay everything again
        }
      });
    });

    // The word "error" means two different things for an EventSource:
    //  - our own error event from the server: it carries data (a message to show)
    //  - the browser's connection error: it carries no data (the server is down, or it refused the request)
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

  const stop = useCallback(() => {
    if (sourceRef.current) dispatch({ type: "stopped" });
    closeConnection();
  }, [closeConnection]);

  useEffect(() => closeConnection, [closeConnection]); // close the connection when the page is left

  return { state, start, stop };
}