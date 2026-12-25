import { useState } from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { apiRequest } from "../../api/client.js";
import { DataState } from "../../components/DataState.jsx";

const topicColors = {
  BRCA1: "#0F766E",
  CFTR: "#2563EB",
  EGFR: "#D97706",
  HBB: "#9333EA",
  TP53: "#E11D48",
};

const metrics = [
  { label: "Unique articles", value: "53,200", caption: "each PMID counted once" },
  { label: "Topic associations", value: "53,303", caption: "103 unique articles in two topics" },
  { label: "Abstract coverage", value: "95.6%", caption: "50,847 unique articles with an abstract" },
  { label: "Topics", value: "5", caption: "BRCA1, CFTR, EGFR, HBB, TP53" },
];

function queryState(isLoading, isError) {
  if (isError) return "error";
  if (isLoading) return "loading";
  return "success";
}

function makeYearRows(points, selectedTopics) {
  const rows = new Map();
  points.forEach((point) => {
    const yearRow = rows.get(point.year) ?? { year: point.year };
    const topic = selectedTopics.find((item) => item.id === point.topic_id);
    if (topic) yearRow[topic.gene_name] = point.count;
    rows.set(point.year, yearRow);
  });
  return [...rows.values()].sort((left, right) => left.year - right.year);
}

function makeChartSummary(points, selectedTopics, unknownYearCount) {
  const topicSummaries = selectedTopics.map((topic) => {
    const values = points
      .filter((point) => point.topic_id === topic.id)
      .sort((left, right) => left.year - right.year)
      .map((point) => `${point.year}: ${point.count} unique articles`)
      .join(", ");
    return `${topic.gene_name}: ${values || "no yearly values"}`;
  });
  return `Synthetic data. Publications per year; counts are unique articles within each topic. ${topicSummaries.join(". ")}. Unknown year: ${unknownYearCount} unique articles.`;
}

function OverviewHeader() {
  return (
    <header className="overview-header">
      <div>
        <h1 id="overview-title">Topic overview</h1>
        <p>Five gene-disease topics from PubMed</p>
      </div>
      <span className="snapshot-chip">Snapshot run 20261220T054033Z</span>
    </header>
  );
}

function KpiGrid() {
  return (
    <DataState status="success">
      <section className="kpi-grid" aria-label="Dataset summary">
        {metrics.map((metric) => (
          <article className="kpi-card" key={metric.label}>
            <p className="kpi-label">{metric.label}</p>
            <p className="kpi-number">{metric.value}</p>
            <p className="kpi-caption">{metric.caption}</p>
          </article>
        ))}
      </section>
    </DataState>
  );
}

function SyntheticLabel() {
  return <span className="synthetic-label">Synthetic data</span>;
}

function PublicationTrendCard({ topics, trendQueries, status, selectedTopicIds, onTopicChange }) {
  const selectedTopics = topics.filter((topic) => selectedTopicIds.includes(topic.id));
  const selectedTopicSet = new Set(selectedTopicIds);
  const selectedTrendResponses = trendQueries
    .map((query, index) => ({ topic: topics[index], data: query.data }))
    .filter(({ topic }) => topic && selectedTopicSet.has(topic.id))
    .map(({ data }) => data)
    .filter(Boolean);
  const trendPoints = selectedTrendResponses.flatMap((response) => response.items);
  const unknownYearCount = selectedTrendResponses.reduce(
    (total, response) => total + response.unknown_year_count,
    0,
  );
  const isSynthetic = selectedTrendResponses.some((response) => response.is_synthetic);
  const chartRows = makeYearRows(trendPoints, selectedTopics);
  const summary = makeChartSummary(trendPoints, selectedTopics, unknownYearCount);
  const viewStatus = status === "success" && selectedTopics.length === 0 ? "empty" : status;

  return (
    <section className="overview-card trend-card" aria-labelledby="trend-title">
      <div className="chart-heading">
        <div>
          <h2 id="trend-title">Publications per year</h2>
          <p>Articles with no known year are counted separately.</p>
        </div>
        {isSynthetic ? <SyntheticLabel /> : null}
      </div>
      <DataState
        status={viewStatus}
        title={viewStatus === "empty" ? "No topics selected" : "Trend data unavailable"}
        message={viewStatus === "empty"
          ? topics.length ? "Select one or more topics to display publication trends." : "No topic records are available for trend comparison."
          : "Publication trends could not be loaded."}
        onRetry={() => window.location.reload()}
      >
        <label className="multi-select-label" htmlFor="trend-topic-select">Topics to chart</label>
        <select
          aria-label="Select topics for publication trend chart"
          className="topic-multiselect"
          id="trend-topic-select"
          multiple
          onChange={(event) => onTopicChange([...event.target.selectedOptions].map((option) => Number(option.value)))}
          size={Math.min(topics.length, 5)}
          value={selectedTopicIds.map(String)}
        >
          {topics.map((topic) => <option key={topic.id} value={topic.id}>{topic.gene_name}</option>)}
        </select>
        <div
          aria-describedby="trend-chart-summary"
          aria-label="Publications per year by topic"
          className="chart-canvas trend-canvas"
          role="img"
        >
          <ResponsiveContainer height="100%" width="100%">
            <LineChart data={chartRows} margin={{ top: 12, right: 18, bottom: 8, left: 2 }}>
              <CartesianGrid stroke="#E6EDF1" strokeDasharray="3 3" />
              <XAxis dataKey="year" tick={{ fill: "#4B5B6B", fontSize: 12 }} />
              <YAxis
                allowDecimals={false}
                label={{ value: "Unique articles", angle: -90, position: "insideLeft", fill: "#4B5B6B", fontSize: 11 }}
                tick={{ fill: "#4B5B6B", fontSize: 11 }}
                width={58}
              />
              <Tooltip formatter={(value) => [`${value} unique articles`, ""]} />
              <Legend />
              {selectedTopics.map((topic) => (
                <Line
                  activeDot={{ r: 4 }}
                  dataKey={topic.gene_name}
                  dot={false}
                  key={topic.id}
                  name={topic.gene_name}
                  stroke={topicColors[topic.gene_name]}
                  strokeWidth={2.5}
                  type="monotone"
                />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </div>
        <p className="sr-only" id="trend-chart-summary">{summary}</p>
        <p className="unknown-year-count">
          Unknown year: <strong>{unknownYearCount.toLocaleString("en-US")} unique articles</strong>
          {isSynthetic ? <span className="synthetic-inline"> · Synthetic data</span> : null}
        </p>
      </DataState>
    </section>
  );
}

function TopicCountsCard({ topics, status }) {
  const topicOrder = ["EGFR", "BRCA1", "CFTR", "TP53", "HBB"];
  const orderedTopics = [...topics].sort((left, right) => topicOrder.indexOf(left.gene_name) - topicOrder.indexOf(right.gene_name));
  const largestCount = Math.max(...orderedTopics.map((topic) => topic.article_count), 0);

  return (
    <section className="overview-card topic-counts-card" aria-labelledby="topic-counts-title">
      <div className="chart-heading topic-count-heading">
        <div>
          <h2 id="topic-counts-title">Topics</h2>
          <p>Counts are unique articles by topic.</p>
        </div>
      </div>
      <DataState
        status={status === "success" && orderedTopics.length === 0 ? "empty" : status}
        title={status === "success" && orderedTopics.length === 0 ? "No topics" : "Topics unavailable"}
        message={status === "success" && orderedTopics.length === 0 ? "No topic records are available." : "Topic counts could not be loaded."}
        onRetry={() => window.location.reload()}
      >
        <ul className="topic-count-list">
          {orderedTopics.map((topic) => {
            const barWidth = largestCount ? Math.max(2, (topic.article_count / largestCount) * 100) : 0;
            return (
              <li className="topic-count-row" key={topic.id}>
                <span aria-hidden="true" className="topic-color-dot" style={{ backgroundColor: topicColors[topic.gene_name] }} />
                <span className="topic-count-name">{topic.gene_name}</span>
                <span aria-hidden="true" className="topic-count-track">
                  <span className="topic-count-bar" style={{ backgroundColor: topicColors[topic.gene_name], width: `${barWidth}%` }} />
                </span>
                <span aria-label={`${topic.article_count.toLocaleString("en-US")} unique articles`} className="topic-count-value">
                  {topic.article_count.toLocaleString("en-US")}
                </span>
              </li>
            );
          })}
        </ul>
      </DataState>
    </section>
  );
}

function MeshFrequencyCard({ topics, selectedTopicId, onTopicChange, query }) {
  const selectedTopic = topics.find((topic) => topic.id === selectedTopicId);
  const meshData = query.data?.items ?? [];
  const isSynthetic = query.data?.is_synthetic === true;
  const meshStatus = queryState(query.isLoading, query.isError);

  return (
    <section className="overview-card mesh-card" aria-labelledby="mesh-title">
      <div className="chart-heading">
        <div>
          <h2 id="mesh-title">MeSH frequency</h2>
          <p>Frequency by unique articles for the selected topic.</p>
        </div>
        {isSynthetic ? <SyntheticLabel /> : null}
      </div>
      <DataState
        status={meshStatus === "success" && meshData.length === 0 ? "empty" : meshStatus}
        title={meshStatus === "success" ? "No MeSH frequencies" : "MeSH data unavailable"}
        message={meshStatus === "success" ? "No terms are available for this topic." : "MeSH frequencies could not be loaded."}
        onRetry={() => query.refetch()}
      >
        <label className="mesh-select-label" htmlFor="mesh-topic-select">Topic</label>
        <select
          className="mesh-topic-select"
          id="mesh-topic-select"
          onChange={(event) => onTopicChange(Number(event.target.value))}
          value={selectedTopicId}
        >
          {topics.map((topic) => <option key={topic.id} value={topic.id}>{topic.gene_name} · {topic.disease_name}</option>)}
        </select>
        {isSynthetic ? <p className="mesh-synthetic-note">Synthetic data · illustrative term labels and counts.</p> : null}
        <div className="chart-canvas mesh-canvas" role="img" aria-label={`MeSH frequency for ${selectedTopic?.gene_name ?? "selected topic"}`}>
          {meshData.length ? (
            <ResponsiveContainer height="100%" width="100%">
              <BarChart data={meshData} layout="vertical" margin={{ top: 4, right: 22, bottom: 12, left: 10 }}>
                <CartesianGrid stroke="#E6EDF1" strokeDasharray="3 3" horizontal={false} />
                <XAxis
                  allowDecimals={false}
                  label={{ value: "Unique articles", position: "insideBottom", offset: -4, fill: "#4B5B6B", fontSize: 11 }}
                  tick={{ fill: "#4B5B6B", fontSize: 11 }}
                  type="number"
                />
                <YAxis dataKey="term" tick={{ fill: "#4B5B6B", fontSize: 12 }} type="category" width={105} />
                <Tooltip formatter={(value) => [`${value} unique articles`, "Frequency"]} />
                <Bar dataKey="count" fill="#0F766E" radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          ) : null}
        </div>
      </DataState>
    </section>
  );
}

export function TopicOverviewPage() {
  const [selectedTopicIds, setSelectedTopicIds] = useState([1, 2, 3, 4, 5]);
  const [selectedMeshTopicId, setSelectedMeshTopicId] = useState(1);
  const topicsQuery = useQuery({ queryKey: ["topics"], queryFn: () => apiRequest("/topics") });
  const topics = topicsQuery.data?.items ?? [];
  const trendQueries = useQueries({
    queries: topics.map((topic) => ({
      queryKey: ["topic-trends", topic.id],
      queryFn: () => apiRequest(`/topics/${topic.id}/trends`),
    })),
  });
  const meshQuery = useQuery({
    queryKey: ["topic-mesh", selectedMeshTopicId],
    queryFn: () => apiRequest(`/topics/${selectedMeshTopicId}/mesh`),
    enabled: Number.isInteger(selectedMeshTopicId),
  });

  const topicStatus = queryState(topicsQuery.isLoading, topicsQuery.isError);
  const trendStatus = topicsQuery.isError
    ? "error"
    : topicsQuery.isLoading || trendQueries.some((query) => query.isLoading)
      ? "loading"
      : trendQueries.some((query) => query.isError)
        ? "error"
        : "success";

  return (
    <section className="overview-page" aria-labelledby="overview-title">
      <OverviewHeader />
      <KpiGrid />

      <div className="overview-main-grid">
        <PublicationTrendCard
          onTopicChange={setSelectedTopicIds}
          selectedTopicIds={selectedTopicIds}
          status={trendStatus}
          topics={topics}
          trendQueries={trendQueries}
        />
        <TopicCountsCard status={topicStatus} topics={topics} />
      </div>

      <MeshFrequencyCard
        onTopicChange={setSelectedMeshTopicId}
        query={meshQuery}
        selectedTopicId={selectedMeshTopicId}
        topics={topics}
      />

      <p className="overview-scope-note">
        Trends and counts cover all articles. Chat and dossiers search the embedded sample of 8,000 abstracts.
      </p>
    </section>
  );
}
