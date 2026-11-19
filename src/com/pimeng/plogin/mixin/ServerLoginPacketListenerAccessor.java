package com.pimeng.plogin.mixin;

import net.minecraft.network.Connection;
import net.minecraft.server.network.ServerLoginPacketListenerImpl;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Accessor;

/** 读取 Login 阶段监听器的连接和 transfer 标记。 */
@Mixin(ServerLoginPacketListenerImpl.class)
public interface ServerLoginPacketListenerAccessor {
    @Accessor("connection")
    Connection plogin$connection();

    @Accessor("transferred")
    boolean plogin$transferred();
}
