using System.Collections.Generic;
using Godot;
using MegaCrit.Sts2.Core.Map;

namespace Sts2MapMod.Routes;

public sealed class RouteAnalysisResult
{
	public required IReadOnlyList<RouteSummary> Routes { get; init; }

	public required string ContextLine { get; init; }

	public required string MetaLine { get; init; }

	public required string StateKey { get; init; }

	public required Dictionary<MapCoord, Control> NodeLookup { get; init; }

	public required int TotalRouteCount { get; init; }

	public required int FilteredRouteCount { get; init; }
}
