import java.io.DataOutputStream;
import org.amadeus.motion.NativeMotion;
import org.amadeus.motion.PlaybackGate;

public final class MotionReplay {
    private static void require(boolean result) {
        if (!result) throw new AssertionError();
    }
    public static void main(String[] args) throws Exception {
        float[] pcm = new float[16000];
        for (int i=0; i<pcm.length; i++) pcm[i] = ((i/160)%7) * .0625f;
        float[] curve = NativeMotion.envelope(pcm,16000);
        require(curve != null && curve.length == 100);
        require(NativeMotion.envelope(new float[]{Float.NaN},16000) == null);
        float[] mood = {-.25f, .5f, .125f, .75f, .125f};
        float[] out = new float[10];
        PlaybackGate gate = new PlaybackGate("session");
        require(gate.grant("session","desktop",1));
        require(gate.begin("session","desktop",1,"a",curve,1000));
        DataOutputStream output = new DataOutputStream(System.out);
        for (int t=0;t<1000;t++) {
            require(gate.progress("session","desktop",1,"a",t));
            require(gate.render(17,t,NativeMotion.IDLE,mood,out));
            for (float value : out) output.writeFloat(value);
        }
        output.flush();
        require(!gate.progress("session","desktop",1,"a",900));
        require(!gate.progress("session","desktop",1,"a",1001));
        require(!gate.grant("session","phone",1));
        require(gate.grant("session","phone",2));
        require(gate.lastConfirmedMs() == 999);
        require(!gate.begin("session","phone",2,"a",curve,1000));
        require(!gate.progress("session","desktop",1,"a",1000));
        require(gate.render(17,1000,NativeMotion.IDLE,mood,out) && out[0]==0);
        require(!gate.begin("other","phone",2,"b",curve,1000));
        require(gate.begin("session","phone",2,"b",curve,1000));
        require(gate.render(17,1001,NativeMotion.IDLE,mood,out) && out[0]==0);
        require(gate.progress("session","phone",2,"b",52));
        require(gate.render(17,1052,NativeMotion.IDLE,mood,out) && out[0]>0);
        gate.stop();
        require(gate.lastConfirmedMs() == 52);
        require(!gate.progress("session","phone",2,"b",56));
        require(gate.render(17,1053,NativeMotion.IDLE,mood,out) && out[0]==0);
        require(!NativeMotion.sample(17,0,0,0,mood,curve,new float[1]));
    }
}
