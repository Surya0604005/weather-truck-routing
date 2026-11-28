"""
Serializers check the JSON the browser sends us (like a form validator).
If something is wrong, DRF produces a clear error message for the field.
"""

from rest_framework import serializers


class PlanRequestSerializer(serializers.Serializer):
    origin = serializers.CharField(max_length=200)
    destination = serializers.CharField(max_length=200)
    departure = serializers.DateTimeField()                      # ISO text, e.g. 2026-11-28T09:00:00Z
    load_lbs = serializers.IntegerField(min_value=0, max_value=200_000)
    interval_miles = serializers.ChoiceField(choices=[10, 25, 50], default=25)


class HeatmapRequestSerializer(serializers.Serializer):
    # [[lat, lon], [lat, lon], ...]
    points = serializers.ListField(
        child=serializers.ListField(child=serializers.FloatField(), min_length=2, max_length=2),
        min_length=1,
        max_length=150,
    )
    departure = serializers.DateTimeField()
    load_lbs = serializers.IntegerField(min_value=0, max_value=200_000)

    def validate_points(self, points):
        for lat, lon in points:
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise serializers.ValidationError("Each point must be a valid [lat, lon].")
        return points
