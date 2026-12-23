package com.sheng.winreboot;

import android.app.Activity;
import android.os.Bundle;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

public class MainActivity extends Activity {
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setPadding(64, 96, 64, 64);

        TextView tv = new TextView(this);
        tv.setText("点击下方按钮可申请 Root 权限或立即重启进入 Windows 11；也可从右上角下拉控制中心点击「切换到 Windows」磁贴。");
        tv.setTextSize(16);
        layout.addView(tv);

        Button btnGrant = new Button(this);
        btnGrant.setText("测试 / 申请 Root 权限");
        btnGrant.setOnClickListener(v -> {
            try {
                Process p = Runtime.getRuntime().exec(new String[]{"su", "-c", "id"});
                int rc = p.waitFor();
                Toast.makeText(this, rc == 0 ? "Root 授权成功" : "Root 授权失败 (rc=" + rc + ")", Toast.LENGTH_SHORT).show();
            } catch (Exception e) {
                Toast.makeText(this, "错误: " + e.getMessage(), Toast.LENGTH_SHORT).show();
            }
        });
        layout.addView(btnGrant);

        Button btnReboot = new Button(this);
        btnReboot.setText("立即重启并进入 Windows");
        btnReboot.setOnClickListener(v -> SwitchToWindowsTileService.rebootToWindows(this));
        layout.addView(btnReboot);

        setContentView(layout);
    }
}
