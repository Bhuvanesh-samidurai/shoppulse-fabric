# Data agent, Ask ShopPulse and Microsoft Copilot

Checked against Microsoft Learn on 2026-12-14. These features change often; check again before quoting.

## Purpose

| | Fabric data agent | Ask ShopPulse | Microsoft Copilot (in Power BI and Fabric) |
|---|---|---|---|
| What it is | A question engine you configure over your data | The chat box inside your Fabric App | Microsoft's general assistant |
| Purpose | Turn a business question into a query and answer | Let a manager ask without leaving the screen, then act | Ask anything about the content you can already open |
| Prime user | Developer configures it; analysts and managers ask | Business manager doing daily work | Business user or analyst exploring |
| State in ShopPulse | Built (`da_shoppulse`, over Gold) | Built as **keyword matching, not AI** | Not set up |

## Side by side

| | Data agent | Ask ShopPulse today | Ask ShopPulse with data agent behind it (target) | Microsoft Copilot |
|---|---|---|---|---|
| Data sources | Up to 5: lakehouse, warehouse, SQL database, mirrored database, semantic model, KQL database; ontology, graph and AI Search are preview | Exported snapshot in the app | Whatever the agent has | Your reports, semantic models and Fabric items; with premium also Microsoft 365 context |
| Query it writes | SQL, DAX, KQL (read only) | None | As the agent | Chosen by Microsoft |
| Your own instructions | Yes, plus up to 100 example queries per source (not for semantic models without preview) | Rules you code | Yes | Limited: through model preparation |
| Choose the AI model | No | No AI | No | No |
| Charts | Yes, in Fabric only; up to 200 rows; colours fixed | The app's own | The app must draw them | Yes, in its own window |
| Answer size | 25 rows, 25 columns | Whatever you code | 25 rows | Not stated |
| Follow-up questions | Yes; history may not be kept | No | You send the context again | Yes |
| Act (flag, mail, write) | No | Buttons in the app | Buttons in the app | Do not count on it |
| Language | English only is supported | Your rules | English | Check current docs |
| Row-level security | Yes, on semantic models | None (snapshot) | Yes, if the user's sign-in is used | Yes |
| Cost | Paid F2+ or P1+ | None | Paid F2+ while in use | Copilot licence; no F capacity required by the connector |
| Status | Generally available | Yours | Not built | Preview |

## Which one should a business user use?

| Situation | Use |
|---|---|
| "I am exploring the report and want to ask anything" | Microsoft Copilot |
| "I am in the app, something looks wrong, I want to know why and act" | Ask ShopPulse |
| "I want answers that follow our business definitions, also in Teams or Microsoft 365 Copilot" | Data agent |
| "I need the full list of orders" | A report page or export, not a chat |
| "Data looks wrong" | Flag button or ticket to the team |

## The most you can get

- Point the agent at the **semantic model** so numbers match the report and row security applies. Add a KQL database only for "right now" questions.
- Prepare the model: clear names, descriptions, verified answers.
- Keep instructions short: answer format, filter and data date, "say when the data does not have it".
- Keep a list of 20 or more real questions with expected answers, and rerun it after every change.
- In the app, pass the screen's filters with the question ("warehouse MUC, last 28 days").

## What no option gives you

- A guarantee against wrong answers.
- Proof of *why* something happened. It can show what moved at the same time.
- A reply in a fixed number of seconds.

## Connecting the data agent to the app

**Untested in ShopPulse.**

```
Manager types question
  -> app adds the screen filters
  -> app gets the signed-in user's token (scope https://api.fabric.microsoft.com/.default)
  -> data agent MCP endpoint
  -> agent queries the semantic model as that user
  -> text answer back
  -> app shows it, draws any chart itself, offers Flag / Mail buttons
```

Endpoint (the agent must be published; the address is also under the agent's Settings):

```
https://api.fabric.microsoft.com/v1/mcp/workspaces/{WorkspaceId}/dataagents/{DataAgentId}/agent
```

Sketch with the MCP TypeScript SDK (`@modelcontextprotocol/sdk`). Read the tool's input names from `listTools` before relying on them:

```ts
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js';

export async function askAgent(url: string, token: string, question: string): Promise<string> {
  const transport = new StreamableHTTPClientTransport(new URL(url), {
    requestInit: { headers: { Authorization: `Bearer ${token}` } },
  });
  const client = new Client({ name: 'ask-shoppulse', version: '0.1.0' });
  await client.connect(transport);
  try {
    const [tool] = (await client.listTools()).tools;              // one tool per agent
    const [argument] = Object.keys(tool.inputSchema.properties ?? {});
    const result = await client.callTool({ name: tool.name, arguments: { [argument]: question } });
    return (result.content as { type: string; text?: string }[])
      .filter((c) => c.type === 'text').map((c) => c.text).join('\n');
  } finally {
    await client.close();
  }
}
```

Open questions a test must answer:

1. Can the browser call the endpoint, or is it blocked by cross-origin rules? If blocked, a small backend service is needed.
2. Which delegated permission the Entra app registration needs (not named on the page read).
3. Whether the reply holds enough structure to draw a chart. If not, the app runs its own DAX against the semantic model for the chart.
4. How long one answer takes.

Each user needs access to the agent and Read on its data. The capacity must be running.

## Sources

- https://learn.microsoft.com/en-us/fabric/data-science/concept-data-agent
- https://learn.microsoft.com/en-us/fabric/data-science/data-agent-add-datasources
- https://learn.microsoft.com/en-us/fabric/data-science/data-agent-visuals
- https://learn.microsoft.com/en-us/fabric/data-science/data-agent-mcp-server
- https://learn.microsoft.com/en-us/fabric/data-science/data-agent-microsoft-365-copilot
- https://learn.microsoft.com/en-us/fabric/iq/connectors/copilot-power-bi-fabric
- https://learn.microsoft.com/en-us/fabric/apps/data-apps-template
