package com.sheng.winreboot;

import android.content.Context;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;
import android.widget.Toast;

public class SwitchToWindowsTileService extends TileService {
    @Override
    public void onStartListening() {
        super.onStartListening();
        Tile tile = getQsTile();
        if (tile != null) {
            tile.setLabel("切换到 Windows");
            tile.setState(Tile.STATE_INACTIVE);
            tile.updateTile();
        }
    }

    @Override
    public void onClick() {
        super.onClick();
        rebootToWindows(this);
    }

    public static void rebootToWindows(Context ctx) {
        try {
            Runtime.getRuntime().exec(new String[]{"su", "-c", "svc power reboot || reboot"});
        } catch (Exception e) {
            Toast.makeText(ctx, "切换失败: " + e.getMessage(), Toast.LENGTH_SHORT).show();
        }
    }
}
