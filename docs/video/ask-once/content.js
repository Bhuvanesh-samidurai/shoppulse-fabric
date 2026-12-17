// EDIT HERE, then run:  python render.py
// Replace [X] [Y] [N] [date] with real values. Screenshots: put a file path
// (relative to this folder, e.g. "ask.png") in askImage / appImage.
window.CONTENT = {
  starts: [0, 15, 30, 45, 60, 75, 90],   // shot start seconds (voice markers)
  end: 105,

  title: "Ask Once, the Team Answers",
  subtitle: "ShopPulse: from one question to one decision",

  askLabel: "Ask ShopPulse (real screen)",
  askImage: "",
  question: "Why are late orders up in Bavaria this week?",
  cap2: "A manager asks in plain words.",

  boxAsk: "Ask ShopPulse: can't answer from Gold alone",
  boxManager: "Manager agent: receives the question",
  cap3: "The agent raises the question to the Manager.",

  managerTop: "Manager agent: receives the question",
  lanes: ["DE1: freshness check", "DE2: schema check", "BI: measure check", "DS: late-risk score", "AI: review check"],
  layers: ["Bronze", "Silver", "Gold", "ML"],
  cap4: "The Manager sends each part to the right team.",

  result: [
    ["answer", "[X]% of Bavarian orders late this week, up from [Y]%"],
    ["main_driver", "wait before handover"],
    ["sources", "Gold fact_delivery, dim_geography, ML pred_delivery_delay"],
    ["data_as_of", "[date]"],
    ["checks", "[N] passed, [N] failed"]        // last line = concept (red outline)
  ],
  cap5: "The answer comes back with its sources, date and checks.",

  appLabel: "Fabric App (real screen)",
  appImage: "",
  flag: "Flag",
  flagXY: [1390, 375],   // top-left of your Flag button in the 1920x1080 frame
  cap6: "The manager decides, and flags the order in the Fabric App.",
  saved: "Flag saved to SQL database (concept, not tested yet)",

  endTitle: "One question. The team answers. The manager decides.",
  endSub: "Concept video. The agent loop is a planned design.",
  endTag: "CONCEPT"   // set to "" to remove the tag on the end card
};
