#import "FTTracker.h"
#include "Core/FingaCore.hpp"
#include <memory>
#include <string>

@implementation FTTracker {
    std::unique_ptr<finga::FingaCore> _core;
}

+ (NSInteger)checkModel:(NSData *)json reason:(NSString **)reason {
    finga::BallModel m;
    std::string err;
    std::string text((const char *)json.bytes, json.length);
    if (!m.load(text, &err)) {
        if (reason) *reason = [NSString stringWithUTF8String:err.c_str()];
        return 0;
    }
    return m.nTrees();
}

- (instancetype)initWithWidth:(int)width height:(int)height fps:(double)fps
                        model:(NSData *)json reason:(NSString **)reason {
    if (!(self = [super init])) return nil;
    _width = width; _height = height;
    _core = std::make_unique<finga::FingaCore>(width, height, fps);
    std::string err;
    std::string text((const char *)json.bytes, json.length);
    if (!_core->loadModel(text, &err)) {
        if (reason) *reason = [NSString stringWithUTF8String:err.c_str()];
        return nil;
    }
    return self;
}

- (NSString *)processBGRA:(const uint8_t *)base bytesPerRow:(size_t)stride frame:(int64_t)seq {
    finga::State s = _core->process(base, (int)stride, 4, seq);
    return [NSString stringWithUTF8String:finga::stateName(s)];
}

- (void)clear { _core->clear(); }

- (NSArray<NSArray<NSValue *> *> *)segments {
    NSMutableArray *out = [NSMutableArray array];
    for (const auto &seg : _core->trail()) {
        NSMutableArray *pts = [NSMutableArray arrayWithCapacity:seg.size()];
        for (const auto &p : seg) {
            CGPoint q = CGPointMake(p.x, p.y);
            [pts addObject:[NSValue valueWithBytes:&q objCType:@encode(CGPoint)]];
        }
        [out addObject:pts];
    }
    return out;
}

- (BOOL)currentX:(double *)x y:(double *)y measured:(BOOL *)measured {
    double a, b; bool m;
    if (!_core->current(a, b, m)) return NO;
    *x = a; *y = b; *measured = m;
    return YES;
}

@end
