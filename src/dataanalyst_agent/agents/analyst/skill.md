# Plotly Reference Patterns

- **Composition / Share:** Donut chart (`px.pie(..., hole=0.4)`), ONLY if <= 5 categories. Otherwise, use horizontal bar.
- **Handle Dates Safely:**
  ```python
  df[date_col] = pd.to_datetime(df[date_col], errors='coerce')
  df = df.dropna(subset=[date_col])
  ```
- **Horizontal Bar Sorting:** Sort ascending in DataFrame so the largest bar appears at the top (`df = df.sort_values(by=val_col, ascending=True)`), keeping top 15 categories.
- **Benchmark Lines:** When computing an average or target benchmark, add a reference line:
  ```python
  fig.add_hline(y=avg_val, line_dash="dash", line_color="gray", annotation_text=f"Avg: {avg_val:.1f}")
  ```
- NEVER use 3D plots (`scatter3d`, `surface`).
