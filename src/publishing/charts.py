"""Small, self-contained Plotly figures and equivalent data tables."""

import plotly.graph_objects as go

INK = "#2d2627"
ACCENT = "#852f49"
GRID = "#e8ddda"
BLUE = "#30576a"


def figure(**layout):
    chart = go.Figure()
    chart.update_layout(
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font={"family": "system-ui, sans-serif", "size": 12, "color": INK},
        margin={"l": 38, "r": 14, "t": 20, "b": 42}, hovermode="closest", **layout,
    )
    chart.update_yaxes(gridcolor=GRID, zerolinecolor=GRID, rangemode="tozero")
    chart.update_xaxes(gridcolor=GRID)
    return chart


def activity(rows, unit, rolling=False):
    chart = figure(legend={"orientation": "h", "y": 1.12}, showlegend=rolling)
    chart.add_bar(x=[row["start"] for row in rows], y=[row["count"] for row in rows], name="Papers",
                  marker_color=["#c8aeb8" if row["partial"] else ACCENT for row in rows],
                  customdata=["Partial coverage or period" if row["partial"] else "Complete coverage"
                              for row in rows],
                  hovertemplate="%{x|%b %d, %Y}<br>%{y} papers<br>%{customdata}<extra></extra>")
    if rolling:
        chart.add_scatter(x=[row["start"] for row in rows], y=[row["rolling"] for row in rows],
                          mode="lines", name="Four-week average", line={"color": BLUE, "width": 2})
    chart.update_xaxes(type="date", tickformat="%b %d" if unit == "week" else "%b %Y", showgrid=False,
                       nticks=7, fixedrange=True)
    chart.update_yaxes(fixedrange=True, tickformat="d")
    return chart.to_json()


def topic_bars(topics):
    rows = list(topics.items())[:8][::-1]
    chart = figure()
    chart.add_bar(x=[count for _, count in rows], y=[topic for topic, _ in rows],
                  orientation="h", marker_color=ACCENT, hovertemplate="%{y}<br>%{x} papers<extra></extra>")
    chart.update_yaxes(type="category", automargin=True, showgrid=False, fixedrange=True)
    chart.update_xaxes(tickformat="d", fixedrange=True)
    return chart.to_json()


def topic_history(rows, topics):
    chart = figure(showlegend=True, legend={"orientation": "h", "y": -0.3}, height=405)
    for topic, color in zip(topics, [ACCENT, BLUE, "#637337", "#775381", "#9d5321"]):
        chart.add_scatter(x=[row["start"] for row in rows],
                          y=[row["share"][topic] if not row["partial"] else None for row in rows],
                          name=topic, mode="lines+markers", line={"color": color})
    chart.update_yaxes(tickformat=".0%")
    chart.update_xaxes(nticks=7, showgrid=False)
    return chart.to_json()
