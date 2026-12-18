import { useEffect, useState } from "react";
import { getActivity, getWebhookDeliveries } from "../api";
import { RequestStatus } from "../components/RequestStatus";
import { Card, EmptyState, PageHeader, Pill } from "../components/ui";
import { useMinWidth } from "../hooks/useMinWidth";
import { eventLabel } from "../labels";
import type { ActivityResponse, WebhookDeliveriesResponse } from "../types";
import { useSingleFlight } from "../useSingleFlight";
import { EventIcon } from "./Overview";

const TABS = [
  { id: "events", label: "Audit trail" },
  { id: "deliveries", label: "Webhook deliveries" },
] as const;

export function Activity() {
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>("events");
  const [eventType, setEventType] = useState<string>("");
  const events = useSingleFlight<ActivityResponse>();
  const deliveries = useSingleFlight<WebhookDeliveriesResponse>();
  const desktop = useMinWidth(768);
  const runEvents = events.run;
  const runDeliveries = deliveries.run;

  useEffect(() => {
    void runEvents(() => getActivity(100, eventType || undefined));
  }, [runEvents, eventType]);
  useEffect(() => {
    void runDeliveries(getWebhookDeliveries);
  }, [runDeliveries]);

  return (
    <div className="space-y-4">
      <PageHeader
        title="Activity"
        description="Every webhook, triage run, proposal, maintainer decision and GitHub execution is recorded."
        actions={
        <div role="tablist" className="glass-panel inline-flex rounded-xl p-1">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={tab === t.id}
              onClick={() => setTab(t.id)}
              className={`rounded-lg px-3 py-1.5 text-xs ${tab === t.id ? "bg-raised text-ink" : "text-muted hover:text-ink"}`}
            >
              {t.label}
            </button>
          ))}
        </div>
        }
      />

      {tab === "events" ? (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="event-filter" className="text-xs text-muted">
              Event type
            </label>
            <select id="event-filter" value={eventType} onChange={(e) => setEventType(e.target.value)} className="rounded-xl border border-line bg-canvas/70 px-2 py-1.5 text-xs">
              <option value="">All events</option>
              {Object.entries(events.data?.event_types ?? {})
                .sort((a, b) => b[1] - a[1])
                .map(([type, count]) => (
                  <option key={type} value={type}>
                    {eventLabel(type)} ({count})
                  </option>
                ))}
            </select>
            <button type="button" onClick={() => void runEvents(() => getActivity(100, eventType || undefined))} className="rounded-xl border border-line bg-panel/70 px-3 py-1.5 text-xs text-muted hover:text-accent">
              Refresh
            </button>
          </div>
          <RequestStatus loading={events.loading} slow={events.slow} error={events.error} onRetry={() => void runEvents(() => getActivity(100, eventType || undefined))} label="Loading activity" />
          {events.data && events.data.items.length === 0 && (
            <EmptyState>No events recorded yet.</EmptyState>
          )}
          {events.data && events.data.items.length > 0 && (
            <ol className="space-y-2" data-testid="activity-list">
              {events.data.items.map((e) => (
                <li key={e.id} className="glass-panel rounded-2xl p-3">
                  <div className="flex flex-wrap items-start gap-3">
                    <EventIcon type={e.event_type} />
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <Pill>{eventLabel(e.event_type)}</Pill>
                        <span className="font-mono text-[11px] text-muted">{e.event_type}</span>
                        <span className="font-mono text-[11px] text-muted">{e.at?.replace("T", " ").slice(0, 19)}</span>
                      </div>
                      <p className="mt-1 break-words text-sm">{e.summary}</p>
                      <p className="mt-1 text-xs text-muted">
                        {e.actor ?? "system"} ({e.actor_type})
                        {e.repository && (
                          <>
                            {" · "}
                            <span className="font-mono">
                              {e.repository}
                              {e.issue_number ? `#${e.issue_number}` : ""}
                            </span>
                          </>
                        )}
                        {e.proposal_id && <> · proposal #{e.proposal_id}</>}
                        {e.delivery_id && <> · delivery <span className="font-mono">{e.delivery_id}</span></>}
                      </p>
                      {Object.keys(e.detail ?? {}).length > 0 && (
                        <details className="mt-2">
                          <summary className="cursor-pointer text-[11px] text-muted hover:text-ink">Payload detail</summary>
                          <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap rounded border border-line bg-canvas p-2 font-mono text-[11px]">{JSON.stringify(e.detail, null, 2)}</pre>
                        </details>
                      )}
                    </div>
                  </div>
                </li>
              ))}
            </ol>
          )}
        </>
      ) : (
        <>
          <RequestStatus loading={deliveries.loading} slow={deliveries.slow} error={deliveries.error} onRetry={() => void runDeliveries(getWebhookDeliveries)} label="Loading deliveries" />
          {deliveries.data && (
            <Card title="Webhook deliveries">
              {deliveries.data.items.length === 0 ? (
                <p className="text-sm text-muted">No webhook deliveries recorded.</p>
              ) : desktop ? (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[46rem] text-left text-xs" aria-label="Webhook deliveries">
                    <thead className="text-muted">
                      <tr className="border-b border-line">
                        <th className="py-2 pr-3 font-normal">Delivery</th>
                        <th className="py-2 pr-3 font-normal">Event</th>
                        <th className="py-2 pr-3 font-normal">Issue</th>
                        <th className="py-2 pr-3 font-normal">Signature</th>
                        <th className="py-2 pr-3 font-normal">Status</th>
                        <th className="py-2 font-normal">Received</th>
                      </tr>
                    </thead>
                    <tbody className="font-mono">
                      {deliveries.data.items.map((d) => (
                        <tr key={d.id} className="border-b border-line/60">
                          <td className="py-2 pr-3">{d.delivery_id}</td>
                          <td className="py-2 pr-3">
                            {d.event}
                            {d.action ? `.${d.action}` : ""}
                          </td>
                          <td className="py-2 pr-3">{d.repository ? `${d.repository}#${d.issue_number}` : "—"}</td>
                          <td className="py-2 pr-3">{d.signature_verified ? <Pill tone="accent">verified</Pill> : <Pill tone="red">failed</Pill>}</td>
                          <td className="py-2 pr-3">{d.status}</td>
                          <td className="py-2 text-muted">{d.received_at?.replace("T", " ").slice(0, 19)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <ul className="space-y-2" aria-label="Webhook deliveries">
                  {deliveries.data.items.map((d) => (
                    <li key={d.id} className="glass-raised rounded-xl p-3 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono">{d.delivery_id}</span>
                        {d.signature_verified ? <Pill tone="accent">verified</Pill> : <Pill tone="red">failed</Pill>}
                      </div>
                      <p className="mt-1 font-mono text-muted">
                        {d.event}
                        {d.action ? `.${d.action}` : ""} · {d.repository ? `${d.repository}#${d.issue_number}` : "—"}
                      </p>
                      <p className="mt-1 text-muted">
                        {d.status} · {d.received_at?.replace("T", " ").slice(0, 19)}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          )}
        </>
      )}
    </div>
  );
}
