using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using Godot;
using MegaCrit.Sts2.Core.Context;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Map;
using MegaCrit.Sts2.Core.Nodes.Screens.Map;
using MegaCrit.Sts2.Core.Runs;
using Sts2MapMod.Map;
using Sts2MapMod.Utils;

namespace Sts2MapMod.Routes;

public static class MapScreenRouteAdapter
{
	private const BindingFlags PrivateInstance = BindingFlags.Instance | BindingFlags.NonPublic;

	private static readonly FieldInfo? RunStateField = typeof(NMapScreen).GetField("_runState", BindingFlags.Instance | BindingFlags.NonPublic);

	private static readonly FieldInfo? MapPointDictionaryField = typeof(NMapScreen).GetField("_mapPointDictionary", BindingFlags.Instance | BindingFlags.NonPublic);

	private static readonly FieldInfo? PathsField = typeof(NMapScreen).GetField("_paths", BindingFlags.Instance | BindingFlags.NonPublic);

	private static readonly PropertyInfo? VisitedMapCoordsProperty = typeof(IRunState).GetProperty("VisitedMapCoords") ?? Type.GetType("MegaCrit.Sts2.Core.Runs.RunState, sts2")?.GetProperty("VisitedMapCoords");

	public static bool TryGetRunState(NMapScreen screen, out IRunState? runState)
	{
		runState = null;
		try
		{
			runState = (IRunState?)(object)RunManager.Instance.DebugOnlyGetState();
			if (runState != null)
			{
				return true;
			}
		}
		catch (Exception ex)
		{
			LogUtil.Warn("RouteAdapter: failed to read RunManager.DebugOnlyGetState(): " + ex.Message);
		}
		try
		{
			object? obj = RunStateField?.GetValue(screen);
			runState = (IRunState?)((obj is IRunState) ? obj : null);
			return runState != null;
		}
		catch (Exception ex2)
		{
			LogUtil.Warn("RouteAdapter: failed to read NMapScreen._runState: " + ex2.Message);
			return false;
		}
	}

	public static bool TryGetNodeDictionary(NMapScreen screen, out Dictionary<MapCoord, NMapPoint>? nodeMap)
	{
		nodeMap = null;
		try
		{
			nodeMap = MapPointDictionaryField?.GetValue(screen) as Dictionary<MapCoord, NMapPoint>;
			if (nodeMap != null && nodeMap.Count > 0)
			{
				return true;
			}
		}
		catch (Exception ex)
		{
			LogUtil.Warn("RouteAdapter: failed to read NMapScreen._mapPointDictionary: " + ex.Message);
		}
		try
		{
			Dictionary<MapCoord, NMapPoint> dictionary = BuildNodeDictionaryFromScene(screen);
			if (dictionary.Count == 0)
			{
				return false;
			}
			nodeMap = dictionary;
			return true;
		}
		catch (Exception ex2)
		{
			LogUtil.Warn("RouteAdapter: failed to build node dictionary from scene tree: " + ex2.Message);
			return false;
		}
	}

	public static bool TryGetPaths(NMapScreen screen, out Dictionary<(MapCoord, MapCoord), IReadOnlyList<TextureRect>>? paths)
	{
		paths = null;
		try
		{
			paths = PathsField?.GetValue(screen) as Dictionary<(MapCoord, MapCoord), IReadOnlyList<TextureRect>>;
			return paths != null;
		}
		catch (Exception ex)
		{
			LogUtil.Warn("RouteAdapter: failed to read NMapScreen._paths: " + ex.Message);
			return false;
		}
	}

	public static Player? TryGetLocalPlayer(IRunState runState)
	{
		try
		{
			return LocalContext.GetMe((IPlayerCollection)(object)runState);
		}
		catch
		{
			return ((IPlayerCollection)runState).Players.FirstOrDefault();
		}
	}

	public static IReadOnlyList<MapCoord> GetVisitedMapCoords(IRunState runState)
	{
		try
		{
			if (VisitedMapCoordsProperty?.GetValue(runState) is IReadOnlyList<MapCoord> result)
			{
				return result;
			}
		}
		catch (Exception ex)
		{
			LogUtil.Warn("RouteAdapter: failed to read VisitedMapCoords: " + ex.Message);
		}
		return Array.Empty<MapCoord>();
	}

	private static Dictionary<MapCoord, NMapPoint> BuildNodeDictionaryFromScene(NMapScreen screen)
	{
		//IL_0037: Unknown result type (might be due to invalid IL or missing references)
		Dictionary<MapCoord, NMapPoint> dictionary = new Dictionary<MapCoord, NMapPoint>();
		foreach (MapNodeView item in MapNodeAdapter.FindAllVisibleNodes(screen))
		{
			Node node = item.Node;
			NMapPoint val = (NMapPoint)(object)((node is NMapPoint) ? node : null);
			if (val != null && TryGetCoord(item, val, out var coord))
			{
				dictionary[coord] = val;
			}
		}
		return dictionary;
	}

	private static bool TryGetCoord(MapNodeView view, NMapPoint point, out MapCoord coord)
	{
		//IL_0007: Unknown result type (might be due to invalid IL or missing references)
		//IL_000c: Unknown result type (might be due to invalid IL or missing references)
		//IL_008a: Unknown result type (might be due to invalid IL or missing references)
		//IL_002a: Unknown result type (might be due to invalid IL or missing references)
		//IL_002f: Unknown result type (might be due to invalid IL or missing references)
		//IL_0073: Unknown result type (might be due to invalid IL or missing references)
		//IL_0078: Unknown result type (might be due to invalid IL or missing references)
		//IL_007a: Unknown result type (might be due to invalid IL or missing references)
		//IL_007b: Unknown result type (might be due to invalid IL or missing references)
		try
		{
			coord = point.Point.coord;
			return true;
		}
		catch
		{
		}
		object? roomData = view.RoomData;
		MapPoint val = (MapPoint)((roomData is MapPoint) ? roomData : null);
		if (val != null)
		{
			coord = val.coord;
			return true;
		}
		try
		{
			if ((view.RoomData?.GetType().GetProperty("coord", BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic))?.GetValue(view.RoomData) is MapCoord val2)
			{
				coord = val2;
				return true;
			}
		}
		catch
		{
		}
		coord = default(MapCoord);
		return false;
	}
}
