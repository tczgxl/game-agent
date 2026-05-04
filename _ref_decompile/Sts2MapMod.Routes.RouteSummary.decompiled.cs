using System.Collections.Generic;
using MegaCrit.Sts2.Core.Map;
using Sts2MapMod.Localization;

namespace Sts2MapMod.Routes;

public sealed class RouteSummary
{
	public required int Index { get; init; }

	public required IReadOnlyList<MapPoint> Points { get; init; }

	public required MapCoord? EntryCoord { get; init; }

	public required double Score { get; init; }

	public required IReadOnlyList<string> ReasonKeys { get; init; }

	public required string ExplanationKey { get; init; }

	public required string ScoreBreakdown { get; init; }

	public int MonsterCount { get; init; }

	public int EliteCount { get; init; }

	public int RestCount { get; init; }

	public int ShopCount { get; init; }

	public int TreasureCount { get; init; }

	public int UnknownCount { get; init; }

	public int BossCount { get; init; }

	public string BuildRowText(int displayIndex)
	{
		string text = MapModL10n.Tf("RouteDisplayIndex", displayIndex) + "  " + MapModL10n.Tf("RouteScore", FormatScore(Score));
		string text2 = $"{MapModL10n.T("RouteEliteShort")} x{EliteCount}   {MapModL10n.T("RouteShopShort")} x{ShopCount}   {MapModL10n.T("RouteRestShort")} x{RestCount}   {MapModL10n.T("RouteUnknownShort")} x{UnknownCount}";
		return text + "\n" + text2;
	}

	public string BuildTooltipText()
	{
		return ScoreBreakdown;
	}

	public static string FormatScore(double value)
	{
		return value.ToString("0.##");
	}
}
