import java.nio.file.Files;
import java.nio.file.Path;
import net.fabricmc.mappingio.MappingReader;
import net.fabricmc.mappingio.MappingWriter;
import net.fabricmc.mappingio.adapter.MappingSourceNsSwitch;
import net.fabricmc.mappingio.format.MappingFormat;
import net.fabricmc.mappingio.format.proguard.ProGuardFileReader;
import net.fabricmc.mappingio.tree.MemoryMappingTree;

final class ComposeMinecraftMappings {
    public static void main(String[] args) throws Exception {
        // Fabric 和 Mojang 的映射都包含同一份服务端混淆名，用它作为合并的源命名空间。
        var mappings = new MemoryMappingTree();
        MappingReader.read(Path.of(args[0]), MappingFormat.TINY_2_FILE, mappings);
        try (var mojang = Files.newBufferedReader(Path.of(args[1]))) {
            ProGuardFileReader.read(mojang, "mojmap", "official",
                    new MappingSourceNsSwitch(mappings, "official"));
        }
        try (var output = MappingWriter.create(Path.of(args[2]), MappingFormat.TINY_2_FILE)) {
            mappings.accept(output);
        }
    }
}
