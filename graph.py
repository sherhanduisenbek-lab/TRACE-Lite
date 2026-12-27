import networkx as nx
import plotly.graph_objects as go

COLORS = {"низкий": "#4f81e8", "средний": "#f0a030", "высокий": "#d9363e"}


def draw(df, table, account, steps=2, chain=None, limit=40):
    graph = nx.DiGraph()
    for (a, b), group in df.groupby(["sender_account", "receiver_account"]):
        graph.add_edge(a, b, total=group["amount"].sum(), count=len(group))
    info = table.set_index("account")
    near = nx.ego_graph(graph, account, radius=steps, undirected=True).nodes
    path, path_nodes = set(), set()
    if chain is not None:
        path = set(zip(chain["sender_account"], chain["receiver_account"]))
        path_nodes = {n for edge in path for n in edge}
    # чтобы граф читался, оставляем самые рискованные счета
    ranked = sorted(near, key=lambda n: (n != account, n not in path_nodes,
                                         -info.loc[n, "risk_score"]))
    sub = graph.subgraph(set(ranked[:limit]) | path_nodes)
    pos = nx.spring_layout(sub, seed=7, k=1.2)

    figure = go.Figure()
    middle_x, middle_y, edge_text = [], [], []
    for a, b, data in sub.edges(data=True):
        (x0, y0), (x1, y1) = pos[a], pos[b]
        marked = (a, b) in path
        figure.add_annotation(x=x1, y=y1, ax=x0, ay=y0, xref="x", yref="y", axref="x",
                              ayref="y", showarrow=True, arrowhead=2, standoff=9,
                              arrowwidth=3 if marked else 1,
                              arrowcolor="#d9363e" if marked else "#999999", text="")
        middle_x.append((x0 + x1) / 2)
        middle_y.append((y0 + y1) / 2)
        edge_text.append(f"{a} → {b}<br>{data['count']} оп. на {data['total']:,.0f} ₸")
    figure.add_scatter(x=middle_x, y=middle_y, mode="markers", hovertext=edge_text,
                       hoverinfo="text", marker=dict(size=10, opacity=0))
    nodes = list(sub.nodes)
    figure.add_scatter(
        x=[pos[n][0] for n in nodes], y=[pos[n][1] for n in nodes],
        mode="markers+text", text=nodes, textposition="top center", hoverinfo="text",
        hovertext=[f"{n}: риск {info.loc[n, 'risk_score']}<br>{info.loc[n, 'reasons']}"
                   for n in nodes],
        marker=dict(size=[26 if n == account else 15 for n in nodes],
                    color=[COLORS[info.loc[n, "level"]] for n in nodes],
                    line=dict(width=[3 if n == account else 0 for n in nodes], color="black")))
    figure.update_layout(height=620, showlegend=False, margin=dict(l=0, r=0, t=10, b=0),
                         xaxis_visible=False, yaxis_visible=False)
    return figure
