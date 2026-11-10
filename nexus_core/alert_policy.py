class AlertPolicy:
    def __init__(
        self,
        high_threshold=85,
        recovery_threshold=60,
        high_checks=3,
        recovery_checks=2,
    ):
        self.high_threshold = high_threshold
        self.recovery_threshold = recovery_threshold
        self.high_checks = high_checks
        self.recovery_checks = recovery_checks

        self.high_count = 0
        self.recovery_count = 0
        self.active = False

    def update(self, value):
        if not self.active:
            if value >= self.high_threshold:
                self.high_count += 1
            else:
                self.high_count = 0

            if self.high_count >= self.high_checks:
                self.active = True
                self.recovery_count = 0
                return "alert"

        else:
            if value < self.recovery_threshold:
                self.recovery_count += 1
            else:
                self.recovery_count = 0

            if self.recovery_count >= self.recovery_checks:
                self.active = False
                self.high_count = 0
                return "recovered"

        return None


if __name__ == "__main__":
    print("=== NEXUS SMART ALERT POLICY TEST ===")

    policy = AlertPolicy()

    readings = [20, 96, 40, 92, 94, 95, 80, 55, 45]

    events = []

    for reading in readings:
        event = policy.update(reading)
        print(f"CPU={reading}% | Event={event}")

        if event:
            events.append(event)

    assert events == ["alert", "recovered"]

    spike = AlertPolicy()

    assert spike.update(98) is None
    assert spike.update(25) is None

    print("\n✅ Sustained high usage alert: PASS")
    print("✅ Recovery confirmation: PASS")
    print("✅ Single temporary spike ignored: PASS")
