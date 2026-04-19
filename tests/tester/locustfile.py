import gevent.subprocess
import gevent
import os
import json
from locust import User, task, between

class UnivoxTesterUser(User):
    wait_time = between(2, 5)

    @task
    def speak_to_agent(self):
        result_file = f"/tmp/locust_result_{id(self)}.json"
        if os.path.exists(result_file):
            os.remove(result_file)

        # ⚡ FIX: stdout=None allows Rust threads to print directly to the Docker console
        # without deadlocking Locust's gevent IPC pipes.
        process = gevent.subprocess.Popen(
            ["python", "src/tester/playwright_turn.py", result_file],
            stdout=None,
            stderr=None
        )
        
        # Yield the greenlet while the OS runs the subprocess
        while process.poll() is None:
            gevent.sleep(0.1)

        # Retrieve the decoupled metrics
        if os.path.exists(result_file):
            with open(result_file, 'r') as f:
                data = json.load(f)
            
            if data["status"] == "success":
                self.environment.events.request.fire(
                    request_type="WebRTC", name="Voice_Turn", response_time=data["latency"], response_length=0, exception=None
                )
            else:
                self.environment.events.request.fire(
                    request_type="WebRTC", name="Voice_Turn", response_time=data["latency"], response_length=0, exception=Exception(data["error"])
                )
            os.remove(result_file)
        else:
            self.environment.events.request.fire(
                request_type="WebRTC", name="Voice_Turn", response_time=0, response_length=0, exception=Exception("LiveKit subprocess crashed silently.")
            )