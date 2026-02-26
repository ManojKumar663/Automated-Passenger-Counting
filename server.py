from flask import Flask, request, jsonify
import mysql.connector


app = Flask(__name__)

DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "Aum123!",
    "database": "apc_server"
}

@app.route("/apc", methods=["POST"])
def receive_data():
    data = request.json

    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        cursor = conn.cursor()

        query = """
        INSERT INTO apc_summary (timestamp, entered, exited)
        VALUES (%s, %s, %s)
        """

        cursor.execute(query, (
            data["timestamp"],
            data["entered"],
            data["exited"]
        ))

        conn.commit()
        cursor.close()
        conn.close()

        print("Received:", data)

        return jsonify({"status": "success"}), 200

    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route("/check")
def check():
    conn = mysql.connector.connect(**DB_CONFIG)
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM apc_summary")
    count = cursor.fetchone()[0]
    cursor.close()
    conn.close()
    return f"Total rows: {count}"

@app.route("/data", methods=["GET"])
def get_data():
    conn = mysql.connector.connect(**DB_CONFIG)
    cursor = conn.cursor(dictionary=True)

    cursor.execute("SELECT * FROM apc_summary ORDER BY timestamp ASC")
    rows = cursor.fetchall()

    cursor.close()
    conn.close()

    return jsonify(rows)

from flask import render_template_string
import pandas as pd

@app.route("/dashboard")
def dashboard():
    conn = mysql.connector.connect(**DB_CONFIG)
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM apc_summary ORDER BY timestamp ASC")
    rows = cursor.fetchall()
    cursor.close()
    conn.close()

    if not rows:
        return "No Data Yet"

    total_entered = sum(r["entered"] for r in rows)
    total_exited = sum(r["exited"] for r in rows)
    total_onboard = max(0,total_entered - total_exited)

    peak_onboard = 0
    current = 0
    for r in rows:
        current += r["entered"] - r["exited"]
        peak_onboard = max(peak_onboard, current)

    timestamps = [r["timestamp"].strftime("%H:%M") for r in rows]
    entered_data = [r["entered"] for r in rows]
    exited_data = [r["exited"] for r in rows]

    return f"""
<!DOCTYPE html>
<html>
<head>
<title>AUTOMATED PASSENGER COUNTING</title>
<meta name="viewport" content="width=device-width, initial-scale=1">

<link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.2/dist/css/bootstrap.min.css" rel="stylesheet">
<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
<link href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.2/css/all.min.css" rel="stylesheet">

<style>
body {{
    background: #f4f7fb;
    font-family: 'Segoe UI', sans-serif;
}}

.header {{
    background: linear-gradient(90deg, #0f2027, #203a43, #2c5364);
    color: white;
    padding: 30px;
    text-align: center;
}}

.metric-card {{
    background: white;
    border-radius: 12px;
    padding: 25px;
    box-shadow: 0 4px 15px rgba(0,0,0,0.08);
    transition: 0.3s;
}}

.metric-card:hover {{
    transform: translateY(-5px);
}}

.chart-box {{
    background: white;
    padding: 25px;
    border-radius: 12px;
    box-shadow: 0 4px 15px rgba(0,0,0,0.05);
}}

.section-title {{
    font-weight: bold;
    margin-bottom: 15px;
}}

.footer {{
    text-align: center;
    padding: 15px;
    font-size: 13px;
    color: gray;
}}
</style>
</head>

<body>

<div class="header">
    <h1>🚍 AUTOMATED PASSENGER COUNTING</h1>
    <p>Real-Time Passenger Intelligence & Mobility Analytics Platform</p>
</div>

<div class="container mt-5">

<div class="row text-center mb-4">

<div class="col-md-3 mb-3">
<div class="metric-card">
<h6>Total Entered</h6>
<h2 class="text-success">{total_entered}</h2>
</div>
</div>

<div class="col-md-3 mb-3">
<div class="metric-card">
<h6>Total Exited</h6>
<h2 class="text-danger">{total_exited}</h2>
</div>
</div>

<div class="col-md-3 mb-3">
<div class="metric-card">
<h6>Current Onboard</h6>
<h2 class="text-primary">{total_onboard}</h2>
</div>
</div>

<div class="col-md-3 mb-3">
<div class="metric-card">
<h6>Peak Onboard</h6>
<h2 class="text-warning">{peak_onboard}</h2>
</div>
</div>

</div>

<div class="row mb-4">

<div class="col-md-8 mb-4">
<div class="chart-box">
<h6 class="section-title">Passenger Movement Timeline</h6>
<canvas id="lineChart"></canvas>
</div>
</div>

<div class="col-md-4 mb-4">
<div class="chart-box">
<h6 class="section-title">Entry vs Exit Distribution</h6>
<canvas id="doughnutChart"></canvas>
</div>
</div>

</div>

<div class="row mb-5">
<div class="col-md-12">
<div class="chart-box">
<h6 class="section-title">Entry & Exit Comparison</h6>
<canvas id="barChart"></canvas>
</div>
</div>
</div>

</div>

<div class="footer">
© 2026 Automated Passenger Counting System | Edge AI Powered Smart Mobility
</div>

<script>
const timestamps = {timestamps};
const enteredData = {entered_data};
const exitedData = {exited_data};

new Chart(document.getElementById('lineChart'), {{
type: 'line',
data: {{
labels: timestamps,
datasets: [
{{label: 'Entered', data: enteredData, borderColor: '#28a745', fill:true, backgroundColor:'rgba(40,167,69,0.2)', tension:0.4}},
{{label: 'Exited', data: exitedData, borderColor: '#dc3545', fill:true, backgroundColor:'rgba(220,53,69,0.2)', tension:0.4}}
]
}}
}});

new Chart(document.getElementById('barChart'), {{
type: 'bar',
data: {{
labels: timestamps,
datasets: [
{{label:'Entered', data:enteredData, backgroundColor:'#28a745'}},
{{label:'Exited', data:exitedData, backgroundColor:'#dc3545'}}
]
}}
}});

new Chart(document.getElementById('doughnutChart'), {{
type: 'doughnut',
data: {{
labels:['Entered','Exited'],
datasets:[{{data:[{total_entered},{total_exited}], backgroundColor:['#28a745','#dc3545']}}]
}}
}});
</script>

</body>
</html>
"""
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)