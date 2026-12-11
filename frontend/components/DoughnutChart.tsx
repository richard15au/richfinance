"use client"

import { Chart as ChartJS, ArcElement, Tooltip, Legend } from "chart.js";
import { Doughnut } from "react-chartjs-2";

ChartJS.register(ArcElement, Tooltip, Legend);

const BACKGROUND_COLORS = ["#0747b6", "#2265d8", "#2f91fa", "#7dc0ff", "#b6d8ff", "#194185"];

const DoughnutChart = ({ labels, values }: DoughnutChartProps) => {
  const data = {
    datasets: [
      {
        label: 'Total',
        data: values,
        backgroundColor: values.map(
          (_, index) => BACKGROUND_COLORS[index % BACKGROUND_COLORS.length]
        ),
      }
    ],
    labels
  }

  return <Doughnut 
    data={data} 
    options={{
      cutout: '60%',
      plugins: {
        legend: {
          display: false
        }
      }
    }}
  />
}

export default DoughnutChart
