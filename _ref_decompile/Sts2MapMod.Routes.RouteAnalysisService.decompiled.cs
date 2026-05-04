using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Reflection;
using Godot;
using MegaCrit.Sts2.Core.Entities.Cards;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Map;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Models.Modifiers;
using MegaCrit.Sts2.Core.Models.Relics;
using MegaCrit.Sts2.Core.Nodes.Screens.Map;
using MegaCrit.Sts2.Core.Runs;
using Sts2MapMod.Core;
using Sts2MapMod.Localization;
using Sts2MapMod.Utils;

namespace Sts2MapMod.Routes;

public static class RouteAnalysisService
{
	private sealed class DisplaySelfCheckSample
	{
		public required string Name { get; init; }

		public double TotalScore { get; init; }

		public int Monsters { get; init; }

		public double MonsterScore { get; init; }

		public double MonsterDelta { get; init; }

		public int Elites { get; init; }

		public double EliteScore { get; init; }

		public double EliteBaseDelta { get; init; }

		public double EliteAct1Delta { get; init; }

		public double EliteHpDelta { get; init; }

		public double EliteRestDelta { get; init; }

		public int Rests { get; init; }

		public double RestScore { get; init; }

		public double RawRestBaseDelta { get; init; }

		public double RestBaseDelta { get; init; }

		public double RawRestHpDelta { get; init; }

		public double RestHpDelta { get; init; }

		public double RawRestUpgradeDelta { get; init; }

		public double RestUpgradeDelta { get; init; }

		public double RawRestRelicDelta { get; init; }

		public double RestRelicDelta { get; init; }

		public double NoRestDelta { get; init; }

		public int Unknowns { get; init; }

		public double RawUnknownPerNode { get; init; }

		public double RawUnknownDelta { get; init; }

		public double UnknownAdjustmentDelta { get; init; }

		public double UnknownPerNode { get; init; }

		public double UnknownDelta { get; init; }

		public int Treasures { get; init; }

		public double TreasureScore { get; init; } = 6.0;

		public double TreasureDelta { get; init; }

		public int Shops { get; init; }

		public double ShopScore { get; init; }

		public double ShopBaseDelta { get; init; }

		public double ShopExtraDelta { get; init; }

		public double ShopTimingDelta { get; init; }

		public double ShopAffordableDelta { get; init; }

		public double ShopEarlyDelta { get; init; }

		public double ShopDiscountDelta { get; init; }

		public double NoShopDelta { get; init; }
	}

	private static bool _displaySelfCheckRan;

	public static RouteAnalysisResult? Build(NMapScreen screen, int? maxRoutesOverride = null, RouteSortMode sortMode = RouteSortMode.Score, bool requireShop = false)
	{
		if (!ConfigLoader.Config.Enabled || !ConfigLoader.Config.RouteAnalysisEnabled)
		{
			return null;
		}
		if (!MapScreenRouteAdapter.TryGetRunState(screen, out IRunState runState) || runState == null)
		{
			return null;
		}
		if (!MapScreenRouteAdapter.TryGetNodeDictionary(screen, out Dictionary<MapCoord, NMapPoint> nodeMap) || nodeMap == null)
		{
			return null;
		}
		Player player = MapScreenRouteAdapter.TryGetLocalPlayer(runState);
		List<RouteSummary> list = EnumerateRoutes(runState, player).ToList();
		if (list.Count == 0)
		{
			return null;
		}
		int count = list.Count;
		_ = ConfigLoader.Config;
		List<RouteSummary> list2 = (requireShop ? list.Where((RouteSummary r) => r.ShopCount > 0).ToList() : list);
		List<RouteSummary> list3 = SortRoutes(list2, sortMode);
		int num = maxRoutesOverride ?? 5;
		List<RouteSummary> routes = ((num <= 0) ? list3 : list3.Take(Math.Max(1, num)).ToList());
		string contextLine = BuildContextLine(player, runState, list2.Count, count);
		string stateKey = BuildStateKey(runState, player);
		return new RouteAnalysisResult
		{
			Routes = routes,
			ContextLine = contextLine,
			MetaLine = BuildMetaLine(player, runState),
			StateKey = stateKey,
			NodeLookup = nodeMap.ToDictionary((KeyValuePair<MapCoord, NMapPoint> kvp) => kvp.Key, (KeyValuePair<MapCoord, NMapPoint> kvp) => (Control)(object)kvp.Value),
			TotalRouteCount = count,
			FilteredRouteCount = list2.Count
		};
	}

	public static void RunDisplaySelfCheckOnce()
	{
		if (_displaySelfCheckRan)
		{
			return;
		}
		_displaySelfCheckRan = true;
		try
		{
			foreach (DisplaySelfCheckSample item in BuildDisplaySelfCheckSamples())
			{
				string breakdown = BuildScoreBreakdown(item.TotalScore, item.Monsters, item.MonsterScore, item.MonsterDelta, item.Elites, item.EliteScore, item.EliteBaseDelta, item.EliteAct1Delta, item.EliteHpDelta, item.EliteRestDelta, item.Rests, item.RestScore, item.RawRestBaseDelta, item.RestBaseDelta, item.RawRestHpDelta, item.RestHpDelta, item.RawRestUpgradeDelta, item.RestUpgradeDelta, item.RawRestRelicDelta, item.RestRelicDelta, item.NoRestDelta, item.Unknowns, item.RawUnknownPerNode, item.RawUnknownDelta, item.UnknownAdjustmentDelta, item.UnknownPerNode, item.UnknownDelta, item.Treasures, item.TreasureScore, item.TreasureDelta, item.Shops, item.ShopScore, item.ShopBaseDelta, item.ShopExtraDelta, item.ShopTimingDelta, item.ShopAffordableDelta, item.ShopEarlyDelta, item.ShopDiscountDelta, item.NoShopDelta);
				ValidateBreakdownDisplay(item.Name, item.TotalScore, breakdown);
			}
			LogUtil.Info("RouteAnalysisService: display self-check passed.");
		}
		catch (Exception ex)
		{
			LogUtil.Error("RouteAnalysisService: display self-check failed.", ex);
		}
	}

	private static IEnumerable<RouteSummary> EnumerateRoutes(IRunState runState, Player? player)
	{
		List<MapPoint> list = ResolveLegalRouteStarts(runState).ToList();
		if (list.Count == 0)
		{
			yield break;
		}
		List<RouteSummary> list2 = new List<RouteSummary>();
		foreach (MapPoint item in list)
		{
			List<MapPoint> path = new List<MapPoint>();
			Traverse(runState, player, item, path, list2);
		}
		List<RouteSummary> ordered = SortRoutes(list2, RouteSortMode.Score);
		for (int i = 0; i < ordered.Count; i++)
		{
			yield return new RouteSummary
			{
				Index = i + 1,
				Points = ordered[i].Points,
				EntryCoord = ordered[i].EntryCoord,
				Score = ordered[i].Score,
				ReasonKeys = ordered[i].ReasonKeys,
				ExplanationKey = ordered[i].ExplanationKey,
				ScoreBreakdown = ordered[i].ScoreBreakdown,
				MonsterCount = ordered[i].MonsterCount,
				EliteCount = ordered[i].EliteCount,
				RestCount = ordered[i].RestCount,
				ShopCount = ordered[i].ShopCount,
				TreasureCount = ordered[i].TreasureCount,
				UnknownCount = ordered[i].UnknownCount,
				BossCount = ordered[i].BossCount
			};
		}
	}

	private static List<RouteSummary> SortRoutes(IEnumerable<RouteSummary> routes, RouteSortMode sortMode)
	{
		return sortMode switch
		{
			RouteSortMode.EliteDesc => (from r in routes
				orderby r.EliteCount descending, r.Score descending, r.RestCount descending, r.Points.Count
				select r).ToList(), 
			RouteSortMode.EliteAsc => (from r in routes
				orderby r.EliteCount, r.Score descending, r.RestCount descending, r.Points.Count
				select r).ToList(), 
			RouteSortMode.MonsterDesc => (from r in routes
				orderby r.MonsterCount descending, r.Score descending, r.EliteCount descending, r.Points.Count
				select r).ToList(), 
			RouteSortMode.MonsterAsc => (from r in routes
				orderby r.MonsterCount, r.Score descending, r.EliteCount descending, r.Points.Count
				select r).ToList(), 
			RouteSortMode.RestDesc => (from r in routes
				orderby r.RestCount descending, r.Score descending, r.EliteCount descending, r.Points.Count
				select r).ToList(), 
			RouteSortMode.RestAsc => (from r in routes
				orderby r.RestCount, r.Score descending, r.EliteCount descending, r.Points.Count
				select r).ToList(), 
			RouteSortMode.UnknownDesc => (from r in routes
				orderby r.UnknownCount descending, r.Score descending, r.EliteCount descending, r.Points.Count
				select r).ToList(), 
			RouteSortMode.UnknownAsc => (from r in routes
				orderby r.UnknownCount, r.Score descending, r.EliteCount descending, r.Points.Count
				select r).ToList(), 
			_ => (from r in routes
				orderby r.Score descending, r.ShopCount, r.EliteCount descending, r.Points.Count
				select r).ToList(), 
		};
	}

	private static void Traverse(IRunState runState, Player? player, MapPoint current, List<MapPoint> path, List<RouteSummary> output)
	{
		//IL_0015: Unknown result type (might be due to invalid IL or missing references)
		//IL_001b: Invalid comparison between Unknown and I4
		path.Add(current);
		if (current.Children.Count == 0 || (int)current.PointType == 7)
		{
			output.Add(ScoreRoute(runState, player, path));
			path.RemoveAt(path.Count - 1);
			return;
		}
		foreach (MapPoint item in from p in current.Children
			orderby p.coord.row, p.coord.col
			select p)
		{
			Traverse(runState, player, item, path, output);
		}
		path.RemoveAt(path.Count - 1);
	}

	private static RouteSummary ScoreRoute(IRunState runState, Player? player, IReadOnlyList<MapPoint> points)
	{
		//IL_0140: Unknown result type (might be due to invalid IL or missing references)
		//IL_0145: Unknown result type (might be due to invalid IL or missing references)
		//IL_0147: Unknown result type (might be due to invalid IL or missing references)
		//IL_014a: Unknown result type (might be due to invalid IL or missing references)
		//IL_016c: Expected I4, but got Unknown
		//IL_0426: Unknown result type (might be due to invalid IL or missing references)
		//IL_041d: Unknown result type (might be due to invalid IL or missing references)
		//IL_0991: Unknown result type (might be due to invalid IL or missing references)
		//IL_0988: Unknown result type (might be due to invalid IL or missing references)
		int num = ((player != null) ? player.Creature.CurrentHp : 0);
		int num2 = Math.Max((player == null) ? 1 : player.Creature.MaxHp, 1);
		float num3 = (float)num / (float)num2;
		int num4 = ((player != null) ? player.Gold : 0);
		bool flag = IsActOne(runState);
		MapColorConfig config = ConfigLoader.Config;
		double num5 = config.RouteScoreEliteWeight;
		double num6 = config.RouteScoreRestWeight;
		double num7 = config.RouteScoreRestLowHpPerStepBonus;
		double num8 = config.RouteScoreRestUpgradeTargetBonus;
		double num9 = config.RouteScoreUnknownWeight;
		double num10 = config.RouteScoreMonsterWeight;
		num10 += (double)GetMonsterActAdjustment(runState, config);
		double num11 = config.RouteScoreShopWeight;
		double num12 = config.RouteScoreShopNoShopPenalty;
		double num13 = config.RouteScoreShopExtraBonus;
		float num14 = Math.Max(0f, config.RouteScoreShopLateBonus);
		float num15 = Math.Max(0f, config.RouteScoreShopAffordableBonus);
		double value = config.RouteScoreShopLowGoldPenalty;
		double num16 = config.RouteScoreTreasureWeight;
		int num17 = CountVisitedShopsThisAct(runState);
		int num18 = 0;
		int num19 = 0;
		int num20 = 0;
		int num21 = 0;
		int num22 = 0;
		int num23 = 0;
		int num24 = 0;
		List<int> list = new List<int>();
		List<int> list2 = new List<int>();
		List<int> list3 = new List<int>();
		for (int i = 0; i < points.Count; i++)
		{
			MapPointType pointType = points[i].PointType;
			switch (pointType - 1)
			{
			case 4:
				num18++;
				break;
			case 5:
				num19++;
				list3.Add(i);
				break;
			case 3:
				num20++;
				list2.Add(i);
				break;
			case 1:
				num21++;
				list.Add(i);
				break;
			case 2:
				num22++;
				break;
			case 0:
				num23++;
				break;
			case 6:
				num24++;
				break;
			}
		}
		List<string> list4 = new List<string>();
		double num25 = 0.0;
		float num26 = EstimateEffectiveShopRemovalCost(player);
		bool flag2 = HasShopDiscountRelic(player);
		float num27 = ((points.Count <= 1 || list.Count == 0) ? 0f : list.Min((int depth) => (float)depth / (float)(points.Count - 1)));
		float num28 = ((num26 <= 0f) ? 1f : Math.Clamp((float)num4 / num26, 0f, 1f));
		int num29 = CountSmithTargets(player);
		float restSiteRelicScore = GetRestSiteRelicScore(player);
		double num30 = 0.0;
		double num31 = 0.0;
		double num32 = 0.0;
		double num33 = 0.0;
		double num34 = 0.0;
		double num35 = 0.0;
		double num36 = 0.0;
		double num37 = 0.0;
		double num38 = 0.0;
		double num39 = 0.0;
		double num40 = 0.0;
		double num41 = 0.0;
		double num42 = 0.0;
		double num43 = 0.0;
		double num44 = 0.0;
		double num45 = 0.0;
		double num46 = 0.0;
		double num47 = 0.0;
		double num48 = num9;
		double num49 = 0.0;
		double rawRestBaseDelta = 0.0;
		double rawRestHpDelta = 0.0;
		double rawRestUpgradeDelta = 0.0;
		double rawRestRelicDelta = 0.0;
		double num50 = num9;
		double num51 = 0.0;
		double unknownAdjustmentDelta = 0.0;
		RouteCustomPreset routeCustomPreset = ResolveActiveCustomPreset(config);
		if (routeCustomPreset != null)
		{
			num37 = (float)num19 * routeCustomPreset.EliteScore;
			num41 = (float)num20 * routeCustomPreset.RestScore;
			num47 = (float)num23 * routeCustomPreset.UnknownScore;
			num49 = (float)num18 * routeCustomPreset.MonsterScore;
			num30 = (float)num21 * routeCustomPreset.ShopScore;
			num25 = num37 + num41 + num47 + num49 + num30;
			return new RouteSummary
			{
				Index = 0,
				Points = points.ToList(),
				EntryCoord = (MapCoord)(((??)runState.CurrentMapCoord) ?? runState.Map.StartingMapPoint.coord),
				Score = num25,
				ReasonKeys = new List<string> { "RouteReasonBalanced" },
				ExplanationKey = "RouteReasonBalanced",
				ScoreBreakdown = BuildCustomPresetScoreBreakdown(num25, num18, routeCustomPreset.MonsterScore, num49, num19, routeCustomPreset.EliteScore, num37, num20, routeCustomPreset.RestScore, num41, num23, routeCustomPreset.UnknownScore, num47, num21, routeCustomPreset.ShopScore, num30),
				MonsterCount = num18,
				EliteCount = num19,
				RestCount = num20,
				ShopCount = num21,
				TreasureCount = num22,
				UnknownCount = num23,
				BossCount = num24
			};
		}
		if (num21 > 0)
		{
			list4.Add("RouteReasonHasShop");
			num30 = (double)num21 * num11;
			num25 += num30;
			int num52 = num17 + num21;
			if (num52 > 1)
			{
				num31 = (double)(num52 - 1) * num13;
				num25 += num31;
				list4.Add("RouteReasonMultipleShops");
			}
			float num53 = ((num14 <= 0f) ? config.RouteScoreShopTimingFallbackWeight : num14);
			float routeScoreShopIdealTimingRatio = config.RouteScoreShopIdealTimingRatio;
			float num54 = MathF.Abs(num27 - routeScoreShopIdealTimingRatio);
			num32 = Math.Round(MathF.Max(0f, 1f - num54 / MathF.Max(0.001f, config.RouteScoreShopTimingWindow)) * num53, 2, MidpointRounding.AwayFromZero);
			num25 += num32;
			if (num27 >= config.RouteScoreShopLateReasonThreshold)
			{
				list4.Add("RouteReasonLateShop");
			}
			if (num27 < config.RouteScoreShopEarlyThreshold)
			{
				float num55 = ((num27 < config.RouteScoreShopEarlyFullThreshold) ? 1f : MathF.Max(0f, (config.RouteScoreShopEarlyThreshold - num27) / MathF.Max(0.001f, config.RouteScoreShopEarlyRange)));
				float num56 = 1f + (1f - num28) * config.RouteScoreShopEarlyAffordabilityScale;
				double num57 = ((num27 < config.RouteScoreShopEarlyPenaltyVeryEarlyThreshold) ? Math.Max(config.RouteScoreShopEarlyPenaltyMinVeryEarly, Math.Abs(value) + (double)config.RouteScoreShopEarlyPenaltyBaseBonusVeryEarly) : Math.Max(config.RouteScoreShopEarlyPenaltyMinEarly, Math.Abs(value) + (double)config.RouteScoreShopEarlyPenaltyBaseBonusEarly));
				num34 = 0.0 - Math.Round((double)num55 * num57 * (double)num56, 2, MidpointRounding.AwayFromZero);
				num25 += num34;
				list4.Add("RouteReasonEarlyShop");
			}
			if (num28 >= 1f)
			{
				num33 = Math.Round(num15 + ((num21 == 1) ? config.RouteScoreShopSingleAffordableBonus : 0f), 2, MidpointRounding.AwayFromZero);
				num25 += num33;
			}
			if (flag2)
			{
				num35 = config.RouteScoreShopDiscountRelicBonus;
				num25 += num35;
				list4.Add("RouteReasonShopDiscount");
			}
		}
		else
		{
			num36 = num12;
			num25 += num36;
			list4.Add("RouteReasonNoShop");
		}
		if (num19 > 0)
		{
			num37 = (double)num19 * num5;
			num25 += num37;
			if (flag && config.RouteScoreEliteAct1Penalty != 0f)
			{
				num38 = (float)num19 * config.RouteScoreEliteAct1Penalty;
				num25 += num38;
			}
			if (num3 < config.RouteScoreEliteRiskHpThreshold)
			{
				num39 = (float)num19 * config.RouteScoreEliteRiskPenalty;
				num25 += num39;
				list4.Add("RouteReasonEliteRisky");
			}
			else if (num3 > config.RouteScoreEliteSafeHpThreshold)
			{
				num39 = (float)num19 * config.RouteScoreEliteSafeBonus;
				num25 += num39;
				list4.Add("RouteReasonEliteSafe");
			}
			bool flag3 = false;
			for (int num58 = 1; num58 < list3.Count; num58++)
			{
				if (list3[num58] - list3[num58 - 1] <= 1)
				{
					flag3 = true;
					break;
				}
			}
			if (flag3 && !HasRestNearElite(list2, list3))
			{
				num40 = config.RouteScoreEliteNoRestPenalty;
				num25 += num40;
				list4.Add("RouteReasonEliteNoRest");
			}
			else if (HasRestNearElite(list2, list3))
			{
				num40 = config.RouteScoreEliteRestBonus;
				num25 += num40;
				list4.Add("RouteReasonEliteRest");
			}
		}
		if (num20 > 0)
		{
			num41 = (double)num20 * num6;
			rawRestBaseDelta = num41;
			num25 += num41;
			int lowHpRestSteps = GetLowHpRestSteps(num3);
			if (lowHpRestSteps > 0 && num7 != 0.0)
			{
				num42 = (double)(num20 * lowHpRestSteps) * num7;
				rawRestHpDelta = num42;
				num25 += num42;
			}
			if (num29 > 0 && num8 != 0.0)
			{
				int num59 = Math.Min(num29, 6);
				num43 = (double)(num20 * num59) * num8;
				rawRestUpgradeDelta = num43;
				num25 += num43;
			}
			if (restSiteRelicScore > 0f)
			{
				num44 = Math.Round((float)num20 * restSiteRelicScore, 2, MidpointRounding.AwayFromZero);
				rawRestRelicDelta = num44;
				num25 += num44;
			}
			if (lowHpRestSteps > 0)
			{
				list4.Add("RouteReasonRestLowHp");
			}
		}
		else if (num3 < config.RouteScoreNoRestLowHpThreshold)
		{
			num45 = config.RouteScoreNoRestLowHpPenalty;
			num25 += num45;
			list4.Add("RouteReasonNoRestLowHp");
		}
		num46 = (double)num22 * num16;
		num25 += num46;
		if (num22 > 0)
		{
			list4.Add("RouteReasonTreasure");
		}
		if (num23 > 0)
		{
			num51 = (double)num23 * num50;
			if (flag && num48 >= num10)
			{
				num48 = num10 + (double)config.RouteScoreUnknownAct1MonsterOffset;
			}
			num47 = (double)num23 * num48;
			unknownAdjustmentDelta = num47 - num51;
			num25 += num47;
			list4.Add("RouteReasonUnknown");
		}
		num49 = (double)num18 * num10;
		num25 += num49;
		return new RouteSummary
		{
			Index = 0,
			Points = points.ToList(),
			EntryCoord = (MapCoord)(((??)runState.CurrentMapCoord) ?? runState.Map.StartingMapPoint.coord),
			Score = num25,
			ReasonKeys = list4.Take(4).ToList(),
			ExplanationKey = (list4.FirstOrDefault((string key) => key != "RouteReasonHasShop" && key != "RouteReasonGoldShop") ?? "RouteReasonBalanced"),
			ScoreBreakdown = BuildScoreBreakdown(num25, num18, num10, num49, num19, num5, num37, num38, num39, num40, num20, num6, rawRestBaseDelta, num41, rawRestHpDelta, num42, rawRestUpgradeDelta, num43, rawRestRelicDelta, num44, num45, num23, num50, num51, unknownAdjustmentDelta, num48, num47, num22, num16, num46, num21, num11, num30, num31, num32, num33, num34, num35, num36),
			MonsterCount = num18,
			EliteCount = num19,
			RestCount = num20,
			ShopCount = num21,
			TreasureCount = num22,
			UnknownCount = num23,
			BossCount = num24
		};
	}

	public static bool HasVisitedShopThisAct(IRunState runState)
	{
		return CountVisitedShopsThisAct(runState) > 0;
	}

	public static int CountVisitedShopsThisAct(IRunState runState)
	{
		//IL_0028: Unknown result type (might be due to invalid IL or missing references)
		//IL_002d: Unknown result type (might be due to invalid IL or missing references)
		//IL_0030: Unknown result type (might be due to invalid IL or missing references)
		//IL_003e: Unknown result type (might be due to invalid IL or missing references)
		//IL_0044: Invalid comparison between Unknown and I4
		try
		{
			IReadOnlyList<MapCoord> visitedMapCoords = MapScreenRouteAdapter.GetVisitedMapCoords(runState);
			if (visitedMapCoords.Count == 0)
			{
				return 0;
			}
			ActMap map = runState.Map;
			int num = 0;
			foreach (MapCoord item in visitedMapCoords)
			{
				MapPoint point = map.GetPoint(item);
				if (point != null && (int)point.PointType == 2)
				{
					num++;
				}
			}
			return num;
		}
		catch (Exception ex)
		{
			LogUtil.Warn("RouteAnalysisService.CountVisitedShopsThisAct: " + ex.Message);
		}
		return 0;
	}

	private static string BuildScoreBreakdown(double totalScore, int monsters, double monsterScore, double monsterDelta, int elites, double eliteScore, double eliteBaseDelta, double eliteAct1Delta, double eliteHpDelta, double eliteRestDelta, int rests, double restScore, double rawRestBaseDelta, double restBaseDelta, double rawRestHpDelta, double restHpDelta, double rawRestUpgradeDelta, double restUpgradeDelta, double rawRestRelicDelta, double restRelicDelta, double noRestDelta, int unknowns, double rawUnknownPerNode, double rawUnknownDelta, double unknownAdjustmentDelta, double unknownPerNode, double unknownDelta, int treasures, double treasureScore, double treasureDelta, int shops, double shopScore, double shopBaseDelta, double shopExtraDelta, double shopTimingDelta, double shopAffordableDelta, double shopEarlyDelta, double shopDiscountDelta, double noShopDelta)
	{
		List<string> list = new List<string>();
		list.Add(MapModL10n.T("RouteBreakdownTitle") ?? "");
		list.Add(MapModL10n.Tf("RouteScore", RouteSummary.FormatScore(totalScore)) ?? "");
		List<string> list2 = list;
		AddWeightedBreakdownLine(list2, "RouteBreakdownEnemy", monsters, monsterScore, monsterDelta);
		AddWeightedBreakdownLine(list2, "RouteBreakdownEliteBase", elites, eliteScore, eliteBaseDelta);
		if (eliteAct1Delta != 0.0)
		{
			list2.Add(MapModL10n.T("RouteBreakdownEliteActOnePenalty") + ": " + FormatSigned(eliteAct1Delta));
		}
		if (eliteHpDelta != 0.0)
		{
			list2.Add(MapModL10n.T("RouteBreakdownEliteHp") + ": " + FormatSigned(eliteHpDelta));
		}
		if (eliteRestDelta != 0.0)
		{
			list2.Add(MapModL10n.T("RouteBreakdownEliteRest") + ": " + FormatSigned(eliteRestDelta));
		}
		AddWeightedBreakdownLine(list2, "RouteBreakdownRestBase", rests, restScore, rawRestBaseDelta);
		if (restHpDelta != 0.0)
		{
			list2.Add(MapModL10n.T("RouteBreakdownRestHp") + ": " + FormatSigned(rawRestHpDelta));
		}
		if (restUpgradeDelta != 0.0)
		{
			list2.Add(MapModL10n.T("RouteBreakdownRestUpgrade") + ": " + FormatSigned(rawRestUpgradeDelta));
		}
		if (restRelicDelta != 0.0)
		{
			list2.Add(MapModL10n.T("RouteBreakdownRestRelic") + ": " + FormatSigned(rawRestRelicDelta));
		}
		if (noRestDelta != 0.0)
		{
			list2.Add(MapModL10n.T("RouteBreakdownNoRest") + ": " + FormatSigned(noRestDelta));
		}
		AddWeightedBreakdownLine(list2, "RouteBreakdownUnknown", unknowns, rawUnknownPerNode, rawUnknownDelta);
		if (unknownAdjustmentDelta != 0.0)
		{
			list2.Add($"{MapModL10n.T("RouteBreakdownUnknownActOneAdjust")}: {unknowns} x {RouteSummary.FormatScore(unknownPerNode - rawUnknownPerNode)} = {FormatSigned(unknownAdjustmentDelta)}");
		}
		AddWeightedBreakdownLine(list2, "RouteBreakdownTreasure", treasures, treasureScore, treasureDelta);
		if (shops > 0)
		{
			AddWeightedBreakdownLine(list2, "RouteBreakdownShopBase", shops, shopScore, shopBaseDelta);
			if (shopExtraDelta != 0.0)
			{
				list2.Add(MapModL10n.T("RouteBreakdownExtraShop") + ": " + FormatSigned(shopExtraDelta));
			}
			if (shopTimingDelta != 0.0)
			{
				list2.Add(MapModL10n.T("RouteBreakdownLateShop") + ": " + FormatSigned(shopTimingDelta));
			}
			if (shopAffordableDelta != 0.0)
			{
				list2.Add(MapModL10n.T("RouteBreakdownAffordableShop") + ": " + FormatSigned(shopAffordableDelta));
			}
			if (shopEarlyDelta != 0.0)
			{
				list2.Add(MapModL10n.T("RouteBreakdownLowGoldShop") + ": " + FormatSigned(shopEarlyDelta));
			}
			if (shopDiscountDelta != 0.0)
			{
				list2.Add(MapModL10n.T("RouteBreakdownDiscountShop") + ": " + FormatSigned(shopDiscountDelta));
			}
		}
		else if (noShopDelta != 0.0)
		{
			list2.Add(MapModL10n.T("RouteBreakdownNoShop") + ": " + FormatSigned(noShopDelta));
		}
		list2.Add(MapModL10n.T("RouteBreakdownTotal") + ": " + RouteSummary.FormatScore(totalScore));
		return string.Join("\n", list2);
	}

	private static void AddWeightedBreakdownLine(List<string> lines, string labelKey, int count, double unitScore, double delta)
	{
		if (delta != 0.0 && count > 0)
		{
			string value = MapModL10n.T(labelKey);
			lines.Add($"{value}: {count} x {RouteSummary.FormatScore(unitScore)} = {FormatSigned(delta)}");
		}
	}

	private static string BuildCustomPresetScoreBreakdown(double totalScore, int monsters, double monsterScore, double monsterDelta, int elites, double eliteScore, double eliteDelta, int rests, double restScore, double restDelta, int unknowns, double unknownScore, double unknownDelta, int shops, double shopScore, double shopDelta)
	{
		List<string> list = new List<string>();
		list.Add(MapModL10n.T("RouteBreakdownTitle") ?? "");
		list.Add(MapModL10n.Tf("RouteScore", RouteSummary.FormatScore(totalScore)) ?? "");
		list.Add(MapModL10n.T("RouteCustomHint"));
		List<string> list2 = list;
		if (monsterDelta != 0.0)
		{
			list2.Add($"{MapModL10n.T("RouteBreakdownEnemy")}: {monsters} x {monsterScore} = {FormatSigned(monsterDelta)}");
		}
		if (eliteDelta != 0.0)
		{
			list2.Add($"{MapModL10n.T("RouteBreakdownEliteBase")}: {elites} x {eliteScore} = {FormatSigned(eliteDelta)}");
		}
		if (restDelta != 0.0)
		{
			list2.Add($"{MapModL10n.T("RouteBreakdownRestBase")}: {rests} x {restScore} = {FormatSigned(restDelta)}");
		}
		if (unknownDelta != 0.0)
		{
			list2.Add($"{MapModL10n.T("RouteBreakdownUnknown")}: {unknowns} x {unknownScore} = {FormatSigned(unknownDelta)}");
		}
		if (shopDelta != 0.0)
		{
			list2.Add($"{MapModL10n.T("RouteBreakdownShopBase")}: {shops} x {shopScore} = {FormatSigned(shopDelta)}");
		}
		list2.Add(MapModL10n.T("RouteBreakdownTotal") + ": " + RouteSummary.FormatScore(totalScore));
		return string.Join("\n", list2);
	}

	private static RouteCustomPreset? ResolveActiveCustomPreset(MapColorConfig cfg)
	{
		if (string.IsNullOrWhiteSpace(cfg.ActiveRouteCustomPresetId))
		{
			return null;
		}
		return cfg.RouteCustomPresets.FirstOrDefault((RouteCustomPreset p) => string.Equals(p.Id, cfg.ActiveRouteCustomPresetId, StringComparison.OrdinalIgnoreCase));
	}

	private static string FormatSigned(double value)
	{
		string text = RouteSummary.FormatScore(value);
		if (!(value >= 0.0))
		{
			return text;
		}
		return "+" + text;
	}

	private static int GetLowHpRestSteps(float hpRatio)
	{
		if (hpRatio >= 0.6f)
		{
			return 0;
		}
		return Math.Max(1, (int)Math.Ceiling((0.6f - hpRatio) / 0.1f));
	}

	private static int CountSmithTargets(Player? player)
	{
		object obj;
		if (player == null)
		{
			obj = null;
		}
		else
		{
			CardPile deck = player.Deck;
			obj = ((deck != null) ? deck.Cards : null);
		}
		if (obj == null)
		{
			return 0;
		}
		return player.Deck.Cards.Count(delegate(CardModel card)
		{
			//IL_001c: Unknown result type (might be due to invalid IL or missing references)
			//IL_0021: Unknown result type (might be due to invalid IL or missing references)
			//IL_0022: Unknown result type (might be due to invalid IL or missing references)
			//IL_0024: Unknown result type (might be due to invalid IL or missing references)
			//IL_0026: Invalid comparison between Unknown and I4
			bool flag = card != null && !card.IsUpgraded && !card.IsBasicStrikeOrDefend;
			if (flag)
			{
				CardType type = card.Type;
				bool flag2 = type - 1 <= 2;
				flag = flag2;
			}
			return flag;
		});
	}

	private static float GetRestSiteRelicScore(Player? player)
	{
		if (player == null)
		{
			return 0f;
		}
		float num = 0f;
		foreach (RelicModel relic in player.Relics)
		{
			if (!(relic is MeatCleaver))
			{
				Girya val = (Girya)(object)((relic is Girya) ? relic : null);
				if (val == null)
				{
					if (!(relic is MiniatureTent))
					{
						if (!(relic is Shovel))
						{
							if (!(relic is RegalPillow))
							{
								if (relic is PaelsGrowth)
								{
									num += 1.6f;
								}
							}
							else
							{
								num += 1.2f;
							}
						}
						else
						{
							num += 2.1f;
						}
					}
					else
					{
						num += 2.4f;
					}
				}
				else
				{
					num += ((val.TimesLifted < 3) ? 3.2f : 0.6f);
				}
			}
			else
			{
				num += 4.5f;
			}
		}
		return num;
	}

	private static float GetMonsterActAdjustment(IRunState runState, MapColorConfig cfg)
	{
		if (IsActOne(runState))
		{
			return cfg.RouteScoreMonsterAct1Bonus;
		}
		if (GetActNumber(runState) < 3)
		{
			return 0f;
		}
		return cfg.RouteScoreMonsterAct3Penalty;
	}

	private static int GetActNumber(IRunState runState)
	{
		try
		{
			if (((object)runState).GetType().GetProperty("Act", BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic)?.GetValue(runState) is int num && num > 0)
			{
				return num;
			}
		}
		catch
		{
		}
		try
		{
			string text = ((object)runState).GetType().GetProperty("Area", BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic)?.GetValue(runState)?.ToString();
			if (!string.IsNullOrWhiteSpace(text))
			{
				if (text.Contains("3", StringComparison.OrdinalIgnoreCase) || text.Contains("Act3", StringComparison.OrdinalIgnoreCase))
				{
					return 3;
				}
				if (text.Contains("2", StringComparison.OrdinalIgnoreCase) || text.Contains("Act2", StringComparison.OrdinalIgnoreCase))
				{
					return 2;
				}
			}
		}
		catch
		{
		}
		return 1;
	}

	private static bool IsActOne(IRunState runState)
	{
		return runState.CurrentActIndex <= 1;
	}

	private static IEnumerable<MapPoint> ResolveLegalRouteStarts(IRunState runState)
	{
		IReadOnlyList<MapCoord> visitedMapCoords = MapScreenRouteAdapter.GetVisitedMapCoords(runState);
		ActMap map = runState.Map;
		bool flag = runState.Modifiers.OfType<Flight>().Any();
		if (visitedMapCoords.Count == 0)
		{
			foreach (MapPoint item in map.StartingMapPoint.Children.OrderBy((MapPoint p) => p.coord.col))
			{
				yield return item;
			}
			yield break;
		}
		MapCoord val = visitedMapCoords[visitedMapCoords.Count - 1];
		MapPoint point = map.GetPoint(val);
		if (point == null)
		{
			yield break;
		}
		if (map.SecondBossMapPoint != null && val == map.BossMapPoint.coord)
		{
			yield return map.SecondBossMapPoint;
			yield break;
		}
		if (val.row == map.GetRowCount() - 1)
		{
			yield return map.BossMapPoint;
			yield break;
		}
		if (flag)
		{
			foreach (MapPoint item2 in from p in map.GetPointsInRow(val.row + 1)
				orderby p.coord.col
				select p)
			{
				yield return item2;
			}
			yield break;
		}
		foreach (MapPoint item3 in point.Children.OrderBy((MapPoint p) => p.coord.col))
		{
			yield return item3;
		}
	}

	private static bool HasRestNearElite(IReadOnlyList<int> restDepths, IReadOnlyList<int> eliteDepths)
	{
		foreach (int eliteDepth in eliteDepths)
		{
			if (restDepths.Any((int restDepth) => Math.Abs(restDepth - eliteDepth) <= 1))
			{
				return true;
			}
		}
		return false;
	}

	private static double ReduceDelta(double source, double overflow, out double reduced)
	{
		if (overflow <= 0.0 || source <= 0.0)
		{
			reduced = source;
			return overflow;
		}
		double num = Math.Min(source, overflow);
		reduced = source - num;
		return overflow - num;
	}

	private static string BuildContextLine(Player? player, IRunState runState, int filteredRouteCount, int totalRouteCount)
	{
		if (player == null)
		{
			return MapModL10n.Tf("RouteCountContext", filteredRouteCount, totalRouteCount);
		}
		CardPile deck = player.Deck;
		int valueOrDefault = ((deck == null) ? ((int?)null) : deck.Cards?.Count).GetValueOrDefault();
		CardPile deck2 = player.Deck;
		int valueOrDefault2 = ((deck2 == null) ? ((int?)null) : deck2.Cards?.Count((CardModel card) => card.IsUpgraded)).GetValueOrDefault();
		return MapModL10n.Tf("RouteContext", player.Creature.CurrentHp, player.Creature.MaxHp, player.Gold, valueOrDefault2, valueOrDefault, filteredRouteCount, totalRouteCount);
	}

	private static string BuildMetaLine(Player? player, IRunState runState)
	{
		return string.Empty;
	}

	private static string BuildStateKey(IRunState runState, Player? player)
	{
		//IL_0041: Unknown result type (might be due to invalid IL or missing references)
		//IL_0061: Unknown result type (might be due to invalid IL or missing references)
		MapCoord? currentMapCoord = runState.CurrentMapCoord;
		bool flag = runState.Modifiers.OfType<Flight>().Any();
		return string.Join("|", new object[8]
		{
			runState.CurrentActIndex,
			currentMapCoord?.col ?? (-1),
			currentMapCoord?.row ?? (-1),
			MapScreenRouteAdapter.GetVisitedMapCoords(runState).Count,
			flag ? 1 : 0,
			(player != null) ? player.Creature.CurrentHp : (-1),
			(player != null) ? player.Creature.MaxHp : (-1),
			(player != null) ? player.Gold : (-1)
		});
	}

	private static float EstimateEffectiveShopRemovalCost(Player? player)
	{
		if (player == null)
		{
			return 75f;
		}
		float num = 75f + 25f * (float)player.ExtraFields.CardShopRemovalsUsed;
		if (player.Relics.OfType<MembershipCard>().Any())
		{
			num *= 0.5f;
		}
		if (player.Relics.OfType<TheCourier>().Any())
		{
			num *= 0.8f;
		}
		return num;
	}

	private static bool HasShopDiscountRelic(Player? player)
	{
		if (player == null)
		{
			return false;
		}
		if (!player.Relics.OfType<MembershipCard>().Any())
		{
			return player.Relics.OfType<TheCourier>().Any();
		}
		return true;
	}

	private static IReadOnlyList<DisplaySelfCheckSample> BuildDisplaySelfCheckSamples()
	{
		return new <>z__ReadOnlyArray<DisplaySelfCheckSample>(new DisplaySelfCheckSample[3]
		{
			new DisplaySelfCheckSample
			{
				Name = "act1-elite-penalty",
				TotalScore = 36.0,
				Monsters = 4,
				MonsterScore = 5.0,
				MonsterDelta = 20.0,
				Elites = 1,
				EliteScore = 6.0,
				EliteBaseDelta = 6.0,
				EliteAct1Delta = -2.0,
				Rests = 2,
				RestScore = 8.0,
				RawRestBaseDelta = 16.0,
				RestBaseDelta = 16.0,
				RawRestHpDelta = 6.0,
				RestHpDelta = 6.0,
				Treasures = 1,
				TreasureScore = 6.0,
				TreasureDelta = 6.0,
				Shops = 2,
				ShopScore = 4.0,
				ShopBaseDelta = 8.0,
				ShopExtraDelta = -3.0,
				ShopTimingDelta = 4.0,
				ShopAffordableDelta = -25.0
			},
			new DisplaySelfCheckSample
			{
				Name = "unknown-adjust",
				TotalScore = 31.0,
				Monsters = 3,
				MonsterScore = 4.0,
				MonsterDelta = 12.0,
				Elites = 1,
				EliteScore = 7.0,
				EliteBaseDelta = 7.0,
				Unknowns = 2,
				RawUnknownPerNode = 5.0,
				RawUnknownDelta = 10.0,
				UnknownPerNode = 3.0,
				UnknownDelta = 6.0,
				UnknownAdjustmentDelta = -4.0,
				Treasures = 1,
				TreasureScore = 6.0,
				TreasureDelta = 6.0
			},
			new DisplaySelfCheckSample
			{
				Name = "plain-mixed",
				TotalScore = 32.0,
				Monsters = 2,
				MonsterScore = 4.0,
				MonsterDelta = 8.0,
				Elites = 1,
				EliteScore = 6.0,
				EliteBaseDelta = 6.0,
				EliteRestDelta = 5.0,
				Rests = 1,
				RestScore = 7.0,
				RawRestBaseDelta = 7.0,
				RestBaseDelta = 7.0,
				Unknowns = 1,
				RawUnknownPerNode = 3.0,
				RawUnknownDelta = 3.0,
				UnknownPerNode = 3.0,
				UnknownDelta = 3.0,
				Shops = 1,
				ShopScore = 3.0,
				ShopBaseDelta = 3.0
			}
		});
	}

	private static void ValidateBreakdownDisplay(string sampleName, double expectedTotal, string breakdown)
	{
		string[] array = breakdown.Split('\n', StringSplitOptions.RemoveEmptyEntries);
		double num = 0.0;
		string[] array2 = array;
		for (int i = 0; i < array2.Length; i++)
		{
			string text = array2[i].Trim();
			if (text.Length != 0 && !(text == MapModL10n.T("RouteBreakdownTitle")) && !text.StartsWith(MapModL10n.T("RouteScore").Split(' ')[0], StringComparison.Ordinal) && !text.StartsWith(MapModL10n.T("RouteBreakdownTotal"), StringComparison.Ordinal))
			{
				num += ParseTrailingSignedValue(text);
				ValidateWeightedLine(sampleName, text);
			}
		}
		if (Math.Abs(num - expectedTotal) > 0.01)
		{
			throw new InvalidOperationException($"sample={sampleName} displayed sum {num} != total {expectedTotal}\n{breakdown}");
		}
	}

	private static void ValidateWeightedLine(string sampleName, string line)
	{
		int num = line.IndexOf(':');
		int num2 = line.LastIndexOf('=');
		int num3 = line.IndexOf('x');
		if (num < 0 || num2 < 0 || num3 < 0 || num3 < num)
		{
			return;
		}
		int num4 = num + 1;
		string s = line.Substring(num4, num3 - num4).Trim();
		num4 = num2 + 1;
		string s2 = line.Substring(num4, line.Length - num4).Trim();
		if (!int.TryParse(s, NumberStyles.Integer, CultureInfo.InvariantCulture, out var result))
		{
			return;
		}
		num4 = num3 + 1;
		if (double.TryParse(line.Substring(num4, num2 - num4).Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out var result2) && double.TryParse(s2, NumberStyles.Float, CultureInfo.InvariantCulture, out var result3))
		{
			double num5 = Math.Round((double)result * result2, 2, MidpointRounding.AwayFromZero);
			if (Math.Abs(num5 - result3) > 0.01)
			{
				throw new InvalidOperationException($"sample={sampleName} weighted line mismatch: '{line}' expected {num5}");
			}
		}
	}

	private static double ParseTrailingSignedValue(string line)
	{
		int num = line.LastIndexOf('=');
		if (num >= 0)
		{
			string text = line;
			int num2 = num + 1;
			if (double.TryParse(text.Substring(num2, text.Length - num2).Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out var result))
			{
				return result;
			}
		}
		int num3 = line.LastIndexOf(':');
		string s;
		if (num3 < 0)
		{
			s = line.Trim();
		}
		else
		{
			string text = line;
			int num2 = num3 + 1;
			s = text.Substring(num2, text.Length - num2).Trim();
		}
		if (double.TryParse(s, NumberStyles.Float, CultureInfo.InvariantCulture, out var result2))
		{
			return result2;
		}
		throw new InvalidOperationException("Could not parse displayed contribution from line '" + line + "'");
	}
}
