// The page's memory of one investigation. Every event from the backend (see backend/events.py) is applied here,
// one at a time, and produces the next state. The screen is drawn from this state and nothing else.
//
// "cards" is the list of stages shown in the timeline, in the order they started. The metrics and trace analysts run
// at the same time, so two cards can be "running" together; a tool_call says which stage it belongs to by name.

export const initialState = {
  status: "idle", // idle | running | done | error | stopped
  run: null, // the run_started data: scenario, agent, stages, services, edges
  live: null, // live runs only: the latest live_phase (phase, message, elapsed, total) plus the failure that was chosen
  cards: [],
  suspects: [], // every suspect_update in order (the service map in 7D reads this)
  answer: null, // the final_answer data
  done: null, // the done data: the answer key, correct flags, usage
  error: null,
};

function newCard(id, data) {
  return { id, step: data.step, label: data.label, status: "running", tools: [], suspects: [], summary: null, modelCalls: 0, tokens: 0 };
}

// The newest card of this stage that is still running (a stage name can appear twice, e.g. verify).
function openCardIndex(cards, step) {
  for (let i = cards.length - 1; i >= 0; i--) {
    if (cards[i].step === step && cards[i].status === "running") return i;
  }
  return -1;
}

function updateCard(cards, step, change) {
  const index = openCardIndex(cards, step);
  if (index === -1) return cards;
  return cards.map((card, i) => (i === index ? change(card) : card));
}

function applyEvent(state, name, data) {
  switch (name) {
    case "run_started":
      return { ...state, run: data };
    case "live_phase":
      return { ...state, live: { ...state.live, ...data } }; // keeps "failure", which only the first phase carries
    case "step_started":
      return { ...state, cards: [...state.cards, newCard(state.cards.length, data)] };
    case "tool_call":
      return { ...state, cards: updateCard(state.cards, data.step, (card) => ({ ...card, tools: [...card.tools, data] })) };
    case "suspect_update":
      return {
        ...state,
        suspects: [...state.suspects, data],
        cards: updateCard(state.cards, data.step, (card) => ({ ...card, suspects: [...card.suspects, data] })),
      };
    case "step_finished":
      return {
        ...state,
        cards: updateCard(state.cards, data.step, (card) => ({
          ...card, status: "done", summary: data.summary, modelCalls: data.model_calls, tokens: data.tokens,
        })),
      };
    case "final_answer":
      return { ...state, answer: data };
    case "done":
      return { ...state, done: data, status: "done" };
    case "error":
      return { ...state, status: "error", error: data.message };
    default:
      return state;
  }
}

export function reducer(state, action) {
  switch (action.type) {
    case "reset":
      return { ...initialState, status: "running" };
    case "event":
      return applyEvent(state, action.name, action.data);
    case "clear":
      return initialState;
    case "failed":
      return { ...state, status: "error", error: action.message };
    case "stopped":
      return { ...state, status: "stopped" };
    default:
      return state;
  }
}
