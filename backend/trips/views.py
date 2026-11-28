"""
The three API endpoints. Views stay thin: validate input, call the planner,
return the result. All the real logic lives in trips/services/.
"""

from rest_framework.decorators import api_view
from rest_framework.response import Response

from .serializers import HeatmapRequestSerializer, PlanRequestSerializer
from .services import planner
from .services.errors import TripError


@api_view(["GET"])
def health(request):
    """Used by the hosting platform (and me) to check the server is alive."""
    return Response({"status": "ok"})


@api_view(["POST"])
def plan_trip(request):
    serializer = PlanRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "Please check your inputs.", "details": serializer.errors}, status=400)

    try:
        result = planner.plan_trip(**serializer.validated_data)
    except TripError as error:
        # Every service error knows its own HTTP status code (see errors.py).
        return Response({"error": str(error)}, status=error.status_code)
    return Response(result)


@api_view(["POST"])
def heatmap(request):
    serializer = HeatmapRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "Please check your inputs.", "details": serializer.errors}, status=400)

    data = serializer.validated_data
    try:
        result = planner.plan_heatmap(
            points=[tuple(p) for p in data["points"]],
            departure=data["departure"],
            load_lbs=data["load_lbs"],
        )
    except TripError as error:
        return Response({"error": str(error)}, status=error.status_code)
    return Response(result)
