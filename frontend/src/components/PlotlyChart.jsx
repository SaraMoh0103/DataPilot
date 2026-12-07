import Plotly from 'plotly.js-dist-min'
import createPlotlyComponentModule from 'react-plotly.js/factory'

// Some bundlers wrap the import in { default: ... }; this handles both cases.
const createPlotlyComponent = createPlotlyComponentModule.default ?? createPlotlyComponentModule
const Plot = createPlotlyComponent(Plotly)

export default function PlotlyChart({ data, layout = {}, height = 300 }) {
  return (
    <Plot
      data={data}
      layout={{
        autosize: true,
        margin: { l: 50, r: 20, t: 20, b: 50 },
        paper_bgcolor: 'rgba(0,0,0,0)',
        plot_bgcolor: 'rgba(0,0,0,0)',
        font: { family: 'inherit', size: 12 },
        ...layout,
      }}
      config={{ displaylogo: false, responsive: true }}
      useResizeHandler
      style={{ width: '100%', height }}
    />
  )
}