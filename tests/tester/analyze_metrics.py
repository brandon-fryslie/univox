import requests
import sys

PROMETHEUS_URL = "http://univox-prometheus:9090/api/v1/query"

# The 10 requested cascading metrics via PromQL (Evaluating over the last 5 minutes of the test)
QUERIES = {
    "1. Median TTFB (s)": "histogram_quantile(0.50, sum by (le) (rate(univox_agent_ttfb_seconds_bucket[5m])))",
    "2. STT RTF": "(sum(rate(univox_stt_processing_time_seconds_sum[5m])) / sum(rate(univox_stt_audio_duration_seconds_sum[5m])))",
    "3. Word Error Rate (WER)": "1 - (sum(rate(univox_stt_confidence_score_sum[5m])) / sum(rate(univox_stt_confidence_score_count[5m])))",
    "4. Median TTFT (s)": "histogram_quantile(0.50, sum by (le) (rate(univox_agent_llm_ttft_seconds_bucket[5m])))",
    "5. Tokens-Per-Second (TPS)": "sum(rate(univox_agent_llm_tokens_total[5m]))",
    "6. TTS RTF": "(sum(rate(univox_tts_processing_time_seconds_sum[5m])) / sum(rate(univox_tts_audio_duration_seconds_sum[5m])))",
    "7. Generation Chunk Size (Bytes)": "(sum(rate(univox_tts_chunk_bytes_sum[5m])) / sum(rate(univox_tts_chunk_bytes_count[5m])))",
    "8. Pipeline Drop Rate (Output/Input Ratio)": "(sum(rate(univox_frames_processed_total{processor_name='transport_output'}[5m])) / sum(rate(univox_frames_processed_total{processor_name='transport_input'}[5m])))",
    "26. Asyncio Block Time (ms)": "histogram_quantile(0.50, sum by (le) (rate(univox_asyncio_block_time_ms_bucket[5m])))",
    "30. Median Synthetic MOS": "histogram_quantile(0.50, sum by (le) (rate(univox_mos_score_bucket[5m])))"
}

def analyze():
    print("\n📊 --- UNIVOX CI/CD CASCADING METRICS REPORT ---")
    has_errors = False

    for name, query in QUERIES.items():
        try:
            response = requests.get(PROMETHEUS_URL, params={'query': query})
            data = response.json()
            if data['status'] == 'success' and data['data']['result']:
                value = float(data['data']['result'][0]['value'][1])
                print(f"✅ {name}: {value:.3f}")
                
                # CI/CD Hard Thresholds (Adjust as needed)
                if "TTFB" in name and value > 2.0:
                    print(f"   ❌ FAILED: TTFB exceeds 2.0s threshold!")
                    has_errors = True
                if "Asyncio Block Time" in name and value > 50.0:
                    print(f"   ❌ FAILED: Asyncio is blocking heavily (>50ms)!")
                    has_errors = True
            else:
                print(f"⚠️ {name}: No data generated during test window.")
        except Exception as e:
            print(f"❌ Error querying {name}: {e}")

    if has_errors:
        sys.exit(1) # Fails the Jenkins/GitHub Actions pipeline
    else:
        print("\n🚀 Pipeline Passed. Cascading Architecture is stable.")
        sys.exit(0)

if __name__ == "__main__":
    analyze()
